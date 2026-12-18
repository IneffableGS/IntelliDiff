import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Braces, FileCode2, Table2, AlertCircle, ShieldAlert } from 'lucide-react';
import type { UnifiedComparisonResult } from '../../types/unifiedCompare';
import { AlignedLinesView } from './TextDiffViewer';

interface StructuredDataViewerProps {
  result: UnifiedComparisonResult;
  highlightPath?: string | null;
}

const STATUS_STYLE: Record<string, { label: string; rowCls: string; badgeCls: string }> = {
  added: { label: '新增', rowCls: 'bg-emerald-50/60', badgeCls: 'text-emerald-800 bg-emerald-100 border-emerald-200' },
  removed: { label: '删除', rowCls: 'bg-red-50/60', badgeCls: 'text-red-800 bg-red-100 border-red-200' },
  modified: { label: '修改', rowCls: 'bg-blue-50/50', badgeCls: 'text-blue-800 bg-blue-100 border-blue-200' },
  type_changed: { label: '类型变更', rowCls: 'bg-amber-50/70', badgeCls: 'text-amber-900 bg-amber-100 border-amber-200' },
  equal: { label: '一致', rowCls: 'bg-white', badgeCls: 'text-slate-600 bg-slate-100 border-slate-200' },
};

export const StructuredDataViewer: React.FC<StructuredDataViewerProps> = ({
  result,
  highlightPath,
}) => {
  const payload = result.extensions.structured_data?.payload;
  const [tab, setTab] = useState<'structured' | 'raw'>('structured');
  const [onlyChanges, setOnlyChanges] = useState(true);
  const [csvPage, setCsvPage] = useState(0);
  const [treeLimit, setTreeLimit] = useState(300);
  const contentRef = useRef<HTMLDivElement | null>(null);
  const CSV_PAGE_SIZE = 80;

  const visibleTreeNodes = useMemo(() => {
    const nodes = payload?.treeNodes || [];
    return onlyChanges ? nodes.filter((n) => n.status !== 'equal') : nodes;
  }, [payload?.treeNodes, onlyChanges]);

  const visibleCsvRows = useMemo(() => {
    const rows = payload?.previewRows || [];
    return onlyChanges ? rows.filter((r) => r.status !== 'equal') : rows;
  }, [payload?.previewRows, onlyChanges]);

  useEffect(() => {
    setTreeLimit(300);
  }, [payload?.treeNodes, onlyChanges]);

  useEffect(() => {
    if (!highlightPath || tab !== 'structured') return;
    const matchIdx = visibleTreeNodes.findIndex((n) => n.path === highlightPath);
    if (matchIdx >= treeLimit) {
      setTreeLimit(Math.min(visibleTreeNodes.length, matchIdx + 120));
    }
    const raf = window.requestAnimationFrame(() => {
      const el = contentRef.current?.querySelector<HTMLElement>('[data-focused-path="true"]');
      el?.scrollIntoView({ block: 'center', behavior: 'smooth' });
    });
    return () => window.cancelAnimationFrame(raf);
  }, [highlightPath, tab, visibleTreeNodes, treeLimit]);

  if (!payload) {
    return <div className="p-6 text-[13px] text-slate-500">缺少结构化数据比对扩展内容</div>;
  }

  const sub = payload.subformat;
  const dupCount =
    (payload.duplicateKeys?.baseline?.length ?? 0) + (payload.duplicateKeys?.target?.length ?? 0);
  const formulaCellCount = Number(payload.stats?.formulaCellCount ?? 0);
  const renderedTreeNodes = visibleTreeNodes.slice(0, treeLimit);

  const pagedCsvRows = visibleCsvRows.slice(csvPage * CSV_PAGE_SIZE, (csvPage + 1) * CSV_PAGE_SIZE);
  const totalCsvPages = Math.max(1, Math.ceil(visibleCsvRows.length / CSV_PAGE_SIZE));

  return (
    <div className="flex flex-col h-full bg-white rounded-none">
      {/* Top Subformat & Mode Bar */}
      <div className="px-3.5 py-2 border-b border-slate-200 bg-slate-50 flex items-center justify-between flex-wrap gap-2">
        <div className="flex items-center gap-1.5">
          <button
            type="button"
            onClick={() => setTab('structured')}
            className={`inline-flex items-center gap-1.5 px-2.5 py-1 text-[12px] font-medium border rounded-[3px] transition-colors ${
              tab === 'structured'
                ? 'bg-[#2563eb] text-white border-[#2563eb]'
                : 'bg-white text-slate-700 border-slate-200 hover:bg-slate-100'
            }`}
          >
            {sub === 'csv' ? <Table2 className="w-3.5 h-3.5" /> : <Braces className="w-3.5 h-3.5" />}
            {sub === 'csv' ? '表格结构视图 (CSV)' : `${sub.toUpperCase()} 结构树视图`}
          </button>
          <button
            type="button"
            onClick={() => setTab('raw')}
            className={`inline-flex items-center gap-1.5 px-2.5 py-1 text-[12px] font-medium border rounded-[3px] transition-colors ${
              tab === 'raw'
                ? 'bg-[#2563eb] text-white border-[#2563eb]'
                : 'bg-white text-slate-700 border-slate-200 hover:bg-slate-100'
            }`}
          >
            <FileCode2 className="w-3.5 h-3.5" />
            原始源码对比
          </button>
        </div>

        <div className="flex items-center gap-3 text-[12px] text-slate-600">
          {sub === 'csv' && (
            <span className="font-mono">
              匹配策略: {payload.matchStrategy === 'primary_key' ? `主键 (${(payload.primaryKey || []).join(',')})` : '行位置'}
            </span>
          )}
          {sub === 'yaml' && payload.documentCount && (
            <span className="font-mono tabular-nums">
              文档分段: {payload.documentCount.baseline} / {payload.documentCount.target}
            </span>
          )}
          {sub === 'xml' && (
            <span className="font-mono text-emerald-700">XXE/DTD 防护已启用</span>
          )}
          {tab === 'structured' && (
            <label className="inline-flex items-center gap-1.5 cursor-pointer select-none">
              <input
                type="checkbox"
                checked={onlyChanges}
                onChange={(e) => {
                  setOnlyChanges(e.target.checked);
                  setCsvPage(0);
                }}
                className="accent-[#2563eb]"
              />
              仅显示差异节点
            </label>
          )}
        </div>
      </div>

      {dupCount > 0 && (
        <div className="px-3.5 py-1.5 bg-amber-50 border-b border-amber-200 text-[12px] text-amber-900 flex items-center gap-1.5">
          <AlertCircle className="w-3.5 h-3.5 shrink-0" />
          检测到 {dupCount} 处重复键风险（Fail-Closed 告警），请在右侧差异面板核查详情。
        </div>
      )}

      {sub === 'csv' && formulaCellCount > 0 && (
        <div className="px-3.5 py-1.5 bg-amber-50 border-b border-amber-200 text-[12px] text-amber-900 flex items-center gap-1.5">
          <ShieldAlert className="w-3.5 h-3.5 shrink-0" />
          检测到 {formulaCellCount} 个包含电子表格公式前缀（= / + / - / @）的单元格，已在界面按纯文本展示，导出并在电子表格软件打开前请核查。
        </div>
      )}

      {/* Main Content */}
      <div ref={contentRef} className="flex-1 min-h-0 overflow-auto">
        {tab === 'raw' ? (
          <AlignedLinesView
            rows={payload.rawAlignedRows || []}
            baselineLabel={`基准 ${sub.toUpperCase()} · ${String(result.baselineArtifact?.name || 'baseline')}`}
            targetLabel={`目标 ${sub.toUpperCase()} · ${String(result.targetArtifact?.name || 'target')}`}
          />
        ) : sub === 'csv' ? (
          <div className="flex flex-col h-full">
            <div className="flex-1 overflow-auto">
              <table className="w-full border-collapse text-[12px] font-mono">
                <thead className="sticky top-0 z-10 bg-slate-100 border-b border-slate-200 text-[12px] font-sans text-slate-700">
                  <tr>
                    <th className="px-2.5 py-2 text-left border-r border-slate-200 w-16">状态</th>
                    <th className="px-2.5 py-2 text-left border-r border-slate-200 w-24">行 / 主键</th>
                    {(payload.columns || []).map((col) => {
                      const inA = (payload.baselineColumns || []).includes(col);
                      const inB = (payload.targetColumns || []).includes(col);
                      return (
                        <th key={col} className="px-2.5 py-2 text-left border-r border-slate-200 whitespace-nowrap">
                          <span>{col}</span>
                          {!inA && <span className="ml-1 text-[12px] text-emerald-700">[+列]</span>}
                          {!inB && <span className="ml-1 text-[12px] text-red-700">[-列]</span>}
                        </th>
                      );
                    })}
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {pagedCsvRows.length === 0 ? (
                    <tr>
                      <td colSpan={(payload.columns?.length || 0) + 2} className="p-8 text-center font-sans text-slate-500">
                        当前视图下无差异行
                      </td>
                    </tr>
                  ) : (
                    pagedCsvRows.map((row, rIdx) => {
                      const st = STATUS_STYLE[row.status] || STATUS_STYLE.equal;
                      const changedSet = new Set(row.changedColumns || []);
                      return (
                        <tr key={rIdx} className={st.rowCls}>
                          <td className="px-2.5 py-1.5 border-r border-slate-200 font-sans">
                            <span className={`text-[12px] px-1.5 py-0.5 border rounded-[2px] ${st.badgeCls}`}>
                              {st.label}
                            </span>
                          </td>
                          <td className="px-2.5 py-1.5 border-r border-slate-200 text-[12px] text-slate-600 tabular-nums whitespace-nowrap">
                            {row.recordKey}
                          </td>
                          {(payload.columns || []).map((col) => {
                            const va = row.baseline?.[col] ?? '';
                            const vb = row.target?.[col] ?? '';
                            const isCellChanged = row.status === 'modified' && changedSet.has(col);
                            return (
                              <td
                                key={col}
                                className={`px-2.5 py-1.5 border-r border-slate-200 align-top ${
                                  isCellChanged ? 'bg-amber-100/70' : ''
                                }`}
                              >
                                {isCellChanged ? (
                                  <div className="space-y-0.5">
                                    <div className="text-red-700 line-through">{va || '∅'}</div>
                                    <div className="text-emerald-800 font-semibold">{vb || '∅'}</div>
                                  </div>
                                ) : row.status === 'removed' ? (
                                  <span className="text-red-800">{va}</span>
                                ) : row.status === 'added' ? (
                                  <span className="text-emerald-800">{vb}</span>
                                ) : (
                                  <span className="text-slate-800">{vb || va}</span>
                                )}
                              </td>
                            );
                          })}
                        </tr>
                      );
                    })
                  )}
                </tbody>
              </table>
            </div>
            {totalCsvPages > 1 && (
              <div className="px-3 py-1.5 border-t border-slate-200 bg-slate-50 flex items-center justify-between text-[12px] font-mono">
                <span>
                  第 {csvPage + 1} / {totalCsvPages} 页（共 {visibleCsvRows.length} 行）
                </span>
                <div className="flex items-center gap-1">
                  <button
                    type="button"
                    disabled={csvPage === 0}
                    onClick={() => setCsvPage((p) => Math.max(0, p - 1))}
                    className="px-2 py-0.5 border border-slate-200 bg-white rounded-[3px] hover:border-[#2563eb] hover:text-[#2563eb] disabled:opacity-40 transition-colors"
                  >
                    上一页
                  </button>
                  <button
                    type="button"
                    disabled={csvPage + 1 >= totalCsvPages}
                    onClick={() => setCsvPage((p) => Math.min(totalCsvPages - 1, p + 1))}
                    className="px-2 py-0.5 border border-slate-200 bg-white rounded-[3px] hover:border-[#2563eb] hover:text-[#2563eb] disabled:opacity-40 transition-colors"
                  >
                    下一页
                  </button>
                </div>
              </div>
            )}
          </div>
        ) : (
          /* JSON / XML / YAML Tree Table */
          <table className="w-full border-collapse text-[12px]">
            <thead className="sticky top-0 z-10 bg-slate-100 border-b border-slate-200 text-[12px] text-slate-600">
              <tr>
                <th className="px-3 py-2 text-left border-r border-slate-200 w-20">状态</th>
                <th className="px-3 py-2 text-left border-r border-slate-200 w-1/3">
                  {sub === 'xml' ? 'XPath / 命名空间' : '路径 (JSONPath / Key)'}
                </th>
                <th className="px-3 py-2 text-left border-r border-slate-200">基准值</th>
                <th className="px-3 py-2 text-left">目标值</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 font-mono">
              {visibleTreeNodes.length === 0 ? (
                <tr>
                  <td colSpan={4} className="p-8 text-center font-sans text-slate-500">
                    {payload.treeNodes?.length ? '当前筛选下无差异节点（可取消“仅显示差异节点”查看全量树）' : '无可展开树节点（可能存在语法/安全错误，请切换“原始源码对比”或查看右侧差异详情）'}
                  </td>
                </tr>
              ) : (
                renderedTreeNodes.map((node, idx) => {
                  const st = STATUS_STYLE[node.status] || STATUS_STYLE.equal;
                  const isHl = Boolean(highlightPath && node.path === highlightPath);
                  return (
                    <tr
                      key={idx}
                      data-focused-path={isHl ? 'true' : undefined}
                      className={`${st.rowCls} ${isHl ? 'outline outline-2 outline-[#2563eb] -outline-offset-2' : ''}`}
                    >
                      <td className="px-3 py-1.5 border-r border-slate-200 font-sans">
                        <span className={`text-[12px] px-1.5 py-0.5 border rounded-[2px] ${st.badgeCls}`}>
                          {st.label}
                        </span>
                      </td>
                      <td className="px-3 py-1.5 border-r border-slate-200 text-slate-800 break-all">
                        <div style={{ paddingLeft: `${Math.min(node.depth, 6) * 10}px` }}>
                          {node.path}
                          {node.namespaceUri && (
                            <span className="ml-1.5 text-[12px] text-slate-500">[{node.namespaceUri}]</span>
                          )}
                        </div>
                      </td>
                      <td className="px-3 py-1.5 border-r border-slate-200 text-slate-800 break-all">
                        {node.baselineType && node.baselineType !== 'missing' && (
                          <span className="mr-1.5 text-[12px] text-slate-500">({node.baselineType})</span>
                        )}
                        {node.baselineValue || '—'}
                      </td>
                      <td className="px-3 py-1.5 text-slate-800 break-all">
                        {node.targetType && node.targetType !== 'missing' && (
                          <span className="mr-1.5 text-[12px] text-slate-500">({node.targetType})</span>
                        )}
                        {node.targetValue || '—'}
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        )}
        {tab === 'structured' && sub !== 'csv' && visibleTreeNodes.length > treeLimit && (
          <div className="px-3 py-2 border-t border-slate-200 bg-slate-50 flex items-center justify-between text-[12px] text-slate-600">
            <span>
              已渐进渲染前 {treeLimit} / {visibleTreeNodes.length} 个结构节点
            </span>
            <button
              type="button"
              onClick={() => setTreeLimit((n) => Math.min(visibleTreeNodes.length, n + 300))}
              className="px-2.5 py-1 border border-slate-300 bg-white hover:border-[#2563eb] hover:text-[#2563eb] rounded-[3px] font-medium transition-colors"
            >
              加载更多 (+{Math.min(300, visibleTreeNodes.length - treeLimit)} 节点)
            </button>
          </div>
        )}
      </div>
    </div>
  );
};

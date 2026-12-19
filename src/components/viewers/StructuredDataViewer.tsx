import React, { useEffect, useMemo, useRef, useState } from 'react';
import { AlertCircle, Braces, FileCode2, Search, ShieldAlert, Table2 } from 'lucide-react';
import type { UnifiedComparisonResult } from '../../types/unifiedCompare';
import { resolveCsvFocusPage } from '../../utils/multiFormatHelpers';
import { GlassRadioGroup, type GlassRadioOption } from '../GlassRadioGroup';
import { AlignedLinesView } from './TextDiffViewer';

interface StructuredDataViewerProps {
  result: UnifiedComparisonResult;
  highlightPath?: string | null;
  highlightRecordKey?: string | null;
  highlightRowIndex?: number | null;
  onSelectPath?: (path: string) => void;
  onSelectCsvRow?: (recordKey: string, rowIndex: number | null) => void;
}

type StructuredTab = 'structured' | 'raw';

const STATUS_STYLE: Record<string, { label: string; rowCls: string; badgeCls: string }> = {
  added: {
    label: '新增',
    rowCls: 'bg-success-soft/55',
    badgeCls: 'wb-badge wb-badge-success',
  },
  removed: {
    label: '删除',
    rowCls: 'bg-danger-soft/60',
    badgeCls: 'wb-badge wb-badge-danger',
  },
  modified: {
    label: '修改',
    rowCls: 'bg-brand-50/55',
    badgeCls: 'wb-badge wb-badge-brand',
  },
  type_changed: {
    label: '类型变更',
    rowCls: 'bg-danger-soft/35',
    badgeCls: 'wb-badge wb-badge-warning',
  },
  equal: {
    label: '一致',
    rowCls: 'bg-surface-0',
    badgeCls: 'wb-badge',
  },
};

export const StructuredDataViewer: React.FC<StructuredDataViewerProps> = ({
  result,
  highlightPath,
  highlightRecordKey,
  highlightRowIndex,
  onSelectPath,
  onSelectCsvRow,
}) => {
  const payload = result.extensions.structured_data?.payload;
  const [tab, setTab] = useState<StructuredTab>('structured');
  const [onlyChanges, setOnlyChanges] = useState(true);
  const [query, setQuery] = useState('');
  const [csvPage, setCsvPage] = useState(0);
  const [treeLimit, setTreeLimit] = useState(300);
  const contentRef = useRef<HTMLDivElement | null>(null);
  const CSV_PAGE_SIZE = 80;

  const sub = payload?.subformat ?? 'json';

  const visibleTreeNodes = useMemo(() => {
    const nodes = payload?.treeNodes || [];
    const q = query.trim().toLowerCase();
    return nodes.filter((n) => {
      if (onlyChanges && n.status === 'equal') return false;
      if (!q) return true;
      return (
        n.path.toLowerCase().includes(q) ||
        (n.baselineValue || '').toLowerCase().includes(q) ||
        (n.targetValue || '').toLowerCase().includes(q)
      );
    });
  }, [payload?.treeNodes, onlyChanges, query]);

  const visibleCsvRows = useMemo(() => {
    const rows = payload?.previewRows || [];
    const q = query.trim().toLowerCase();
    return rows.filter((r) => {
      if (onlyChanges && r.status === 'equal') return false;
      if (!q) return true;
      if ((r.recordKey || '').toLowerCase().includes(q)) return true;
      const vals = [
        ...Object.values(r.baseline || {}),
        ...Object.values(r.target || {}),
      ];
      return vals.some((v) => String(v || '').toLowerCase().includes(q));
    });
  }, [payload?.previewRows, onlyChanges, query]);

  useEffect(() => {
    setTreeLimit(300);
    setCsvPage(0);
  }, [payload?.treeNodes, payload?.previewRows, onlyChanges, query]);

  // Tree focus jump
  useEffect(() => {
    if (!highlightPath || tab !== 'structured' || sub === 'csv') return;
    const matchIdx = visibleTreeNodes.findIndex((n) => n.path === highlightPath);
    if (matchIdx >= treeLimit) {
      setTreeLimit(Math.min(visibleTreeNodes.length, matchIdx + 120));
    }
    const raf = window.requestAnimationFrame(() => {
      const el = contentRef.current?.querySelector<HTMLElement>('[data-focused-path="true"]');
      el?.scrollIntoView({ block: 'center', behavior: 'smooth' });
    });
    return () => window.cancelAnimationFrame(raf);
  }, [highlightPath, tab, sub, visibleTreeNodes, treeLimit]);

  // CSV focus jump + auto-pagination
  useEffect(() => {
    if (tab !== 'structured' || sub !== 'csv') return;
    if (!highlightRecordKey && highlightRowIndex == null) return;
    const resolved = resolveCsvFocusPage(
      visibleCsvRows,
      highlightRecordKey,
      highlightRowIndex,
      CSV_PAGE_SIZE
    );
    if (resolved && resolved.page !== csvPage) {
      setCsvPage(resolved.page);
    }
    const raf = window.requestAnimationFrame(() => {
      const el = contentRef.current?.querySelector<HTMLElement>('[data-focused-csv="true"]');
      el?.scrollIntoView({ block: 'center', behavior: 'smooth' });
    });
    return () => window.cancelAnimationFrame(raf);
  }, [highlightRecordKey, highlightRowIndex, tab, sub, visibleCsvRows, csvPage]);

  if (!payload) {
    return <div className="p-6 text-[13px] text-ink-500">缺少结构化数据比对扩展内容</div>;
  }

  const dupCount =
    (payload.duplicateKeys?.baseline?.length ?? 0) + (payload.duplicateKeys?.target?.length ?? 0);
  const formulaCellCount = Number(payload.stats?.formulaCellCount ?? 0);
  const renderedTreeNodes = visibleTreeNodes.slice(0, treeLimit);

  const pagedCsvRows = visibleCsvRows.slice(csvPage * CSV_PAGE_SIZE, (csvPage + 1) * CSV_PAGE_SIZE);
  const totalCsvPages = Math.max(1, Math.ceil(visibleCsvRows.length / CSV_PAGE_SIZE));

  const tabOptions: GlassRadioOption<StructuredTab>[] = [
    {
      value: 'structured',
      label: (
        <span className="inline-flex items-center gap-1.5">
          {sub === 'csv' ? <Table2 className="w-3.5 h-3.5" /> : <Braces className="w-3.5 h-3.5" />}
          {sub === 'csv' ? '表格结构视图 (CSV)' : `${sub.toUpperCase()} 结构树视图`}
        </span>
      ),
    },
    {
      value: 'raw',
      label: (
        <span className="inline-flex items-center gap-1.5">
          <FileCode2 className="w-3.5 h-3.5" />
          原始源码对比
        </span>
      ),
    },
  ];

  return (
    <div className="flex flex-col h-full bg-surface-0 rounded-none">
      {/* Top Subformat & Mode Bar */}
      <div className="px-3.5 py-2 border-b border-border-subtle bg-surface-1 flex items-center justify-between flex-wrap gap-2.5">
        <GlassRadioGroup
          ariaLabel="结构化数据视图切换"
          value={tab}
          options={tabOptions}
          onChange={setTab}
        />

        <div className="flex items-center gap-3 flex-wrap text-[12px] text-ink-600">
          {sub === 'csv' && (
            <span className="wb-mono">
              匹配策略:{' '}
              {payload.matchStrategy === 'primary_key'
                ? `主键 (${(payload.primaryKey || []).join(',')})`
                : '行位置'}
            </span>
          )}
          {sub === 'yaml' && payload.documentCount && (
            <span className="wb-mono wb-num">
              文档分段: {payload.documentCount.baseline} / {payload.documentCount.target}
            </span>
          )}
          {sub === 'xml' && <span className="wb-badge wb-badge-success">XXE/DTD 防护已启用</span>}

          {tab === 'structured' && (
            <>
              <div className="relative">
                <Search className="w-3.5 h-3.5 text-ink-400 absolute left-2.5 top-1/2 -translate-y-1/2 pointer-events-none" />
                <input
                  type="text"
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  placeholder={sub === 'csv' ? '筛选主键或单元格...' : '筛选路径或键值...'}
                  className="wb-input h-7 pl-8 pr-2.5 text-[12px] w-44"
                />
              </div>

              <button
                type="button"
                role="switch"
                aria-checked={onlyChanges}
                onClick={() => {
                    setOnlyChanges((v) => !v);
                    setCsvPage(0);
                  }}
                className={`wb-switch ${onlyChanges ? 'is-on' : ''}`}
              >
                <span className="wb-switch-knob" aria-hidden="true" />
                <span>{sub === 'csv' ? '仅差异行' : '仅差异节点'}</span>
              </button>
            </>
          )}
        </div>
      </div>

      {dupCount > 0 && (
        <div className="px-3.5 py-1.5 bg-danger-soft/50 border-b border-danger-line text-[12px] text-danger flex items-center gap-1.5">
          <AlertCircle className="w-3.5 h-3.5 shrink-0" />
          <span>检测到 {dupCount} 处重复键风险（Fail-Closed 告警），请在右侧差异面板核查详情。</span>
        </div>
      )}

      {sub === 'csv' && formulaCellCount > 0 && (
        <div className="px-3.5 py-1.5 bg-danger-soft/45 border-b border-danger-line text-[12px] text-danger flex items-center gap-1.5">
          <ShieldAlert className="w-3.5 h-3.5 shrink-0" />
          <span>
            检测到 {formulaCellCount} 个包含电子表格公式前缀（= / + / - / @）的单元格，已在界面按纯文本展示，导出并在电子表格软件打开前请核查。
          </span>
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
              <table className="w-full border-collapse text-[12px] wb-mono">
                <thead className="sticky top-0 z-10 bg-surface-1 border-b border-border-subtle text-[12px] font-sans text-ink-700">
                  <tr>
                    <th className="px-2.5 py-2 text-left border-r border-border-subtle w-20">状态</th>
                    <th className="px-2.5 py-2 text-left border-r border-border-subtle w-28">行 / 主键</th>
                    {(payload.columns || []).map((col) => {
                      const inA = (payload.baselineColumns || []).includes(col);
                      const inB = (payload.targetColumns || []).includes(col);
                      return (
                        <th key={col} className="px-2.5 py-2 text-left border-r border-border-subtle whitespace-nowrap">
                          <span>{col}</span>
                          {!inA && <span className="ml-1 text-[12px] text-success">[+列]</span>}
                          {!inB && <span className="ml-1 text-[12px] text-danger">[-列]</span>}
                        </th>
                      );
                    })}
                  </tr>
                </thead>
                <tbody className="divide-y divide-border-subtle/60">
                  {pagedCsvRows.length === 0 ? (
                    <tr>
                      <td
                        colSpan={(payload.columns?.length || 0) + 2}
                        className="p-8 text-center font-sans text-ink-500"
                      >
                        当前筛选下无差异行
                      </td>
                    </tr>
                  ) : (
                    pagedCsvRows.map((row, rIdx) => {
                      const st = STATUS_STYLE[row.status] || STATUS_STYLE.equal;
                      const changedSet = new Set(row.changedColumns || []);
                      const isHl = Boolean(
                        (highlightRecordKey && row.recordKey === highlightRecordKey) ||
                          (highlightRowIndex != null &&
                            (row.baselineRow === highlightRowIndex || row.targetRow === highlightRowIndex))
                      );
                      return (
                        <tr
                          key={`${row.recordKey}-${rIdx}`}
                          data-focused-csv={isHl ? 'true' : undefined}
                          onClick={() => {
                            if (onSelectCsvRow && row.status !== 'equal') {
                              onSelectCsvRow(row.recordKey, row.baselineRow ?? row.targetRow);
                            }
                          }}
                          className={`${st.rowCls} ${
                            onSelectCsvRow && row.status !== 'equal' ? 'cursor-pointer hover:brightness-[0.98]' : ''
                          } ${isHl ? 'outline outline-2 outline-brand-600 -outline-offset-2' : ''}`}
                        >
                          <td className="px-2.5 py-1.5 border-r border-border-subtle font-sans">
                            <span className={st.badgeCls}>{st.label}</span>
                          </td>
                          <td className="px-2.5 py-1.5 border-r border-border-subtle text-[12px] text-ink-700 wb-num whitespace-nowrap">
                            {row.recordKey}
                          </td>
                          {(payload.columns || []).map((col) => {
                            const va = row.baseline?.[col] ?? '';
                            const vb = row.target?.[col] ?? '';
                            const isCellChanged = row.status === 'modified' && changedSet.has(col);
                            return (
                              <td
                                key={col}
                                className={`px-2.5 py-1.5 border-r border-border-subtle align-top ${
                                  isCellChanged ? 'bg-danger-soft/45' : ''
                                }`}
                              >
                                {isCellChanged ? (
                                  <div className="space-y-0.5">
                                    <div className="text-danger line-through">{va || '∅'}</div>
                                    <div className="text-success font-semibold">{vb || '∅'}</div>
                                  </div>
                                ) : row.status === 'removed' ? (
                                  <span className="text-danger">{va}</span>
                                ) : row.status === 'added' ? (
                                  <span className="text-success">{vb}</span>
                                ) : (
                                  <span className="text-ink-800">{vb || va}</span>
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
              <div className="px-3.5 py-2 border-t border-border-subtle bg-surface-1 flex items-center justify-between text-[12px] wb-mono wb-num">
                <span className="text-ink-600">
                  第 {csvPage + 1} / {totalCsvPages} 页（共 {visibleCsvRows.length} 行）
                </span>
                <div className="flex items-center gap-1.5">
                  <button
                    type="button"
                    disabled={csvPage === 0}
                    onClick={() => setCsvPage((p) => Math.max(0, p - 1))}
                    className="wb-btn-secondary h-7 px-2.5 text-[12px] disabled:opacity-40"
                  >
                    上一页
                  </button>
                  <button
                    type="button"
                    disabled={csvPage + 1 >= totalCsvPages}
                    onClick={() => setCsvPage((p) => Math.min(totalCsvPages - 1, p + 1))}
                    className="wb-btn-secondary h-7 px-2.5 text-[12px] disabled:opacity-40"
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
            <thead className="sticky top-0 z-10 bg-surface-1 border-b border-border-subtle text-[12px] text-ink-600">
              <tr>
                <th className="px-3 py-2 text-left border-r border-border-subtle w-24">状态</th>
                <th className="px-3 py-2 text-left border-r border-border-subtle w-1/3">
                  {sub === 'xml' ? 'XPath / 命名空间' : '路径 (JSONPath / Key)'}
                </th>
                <th className="px-3 py-2 text-left border-r border-border-subtle">基准值</th>
                <th className="px-3 py-2 text-left">目标值</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border-subtle/60 wb-mono">
              {visibleTreeNodes.length === 0 ? (
                <tr>
                  <td colSpan={4} className="p-8 text-center font-sans text-ink-500">
                    {payload.treeNodes?.length
                      ? '当前筛选下无差异节点（可关闭“仅差异节点”或清空搜索查看全量树）'
                      : '无可展开树节点（可能存在语法/安全错误，请切换“原始源码对比”或查看右侧差异详情）'}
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
                      onClick={() => {
                        if (onSelectPath && node.status !== 'equal') {
                          onSelectPath(node.path);
                        }
                      }}
                      className={`${st.rowCls} ${
                        onSelectPath && node.status !== 'equal' ? 'cursor-pointer hover:brightness-[0.98]' : ''
                      } ${isHl ? 'outline outline-2 outline-brand-600 -outline-offset-2' : ''}`}
                    >
                      <td className="px-3 py-1.5 border-r border-border-subtle font-sans">
                        <span className={st.badgeCls}>{st.label}</span>
                      </td>
                      <td className="px-3 py-1.5 border-r border-border-subtle text-ink-900 break-all">
                        <div style={{ paddingLeft: `${Math.min(node.depth, 6) * 10}px` }}>
                          {node.path}
                          {node.namespaceUri && (
                            <span className="ml-1.5 text-[12px] text-ink-500">[{node.namespaceUri}]</span>
                          )}
                        </div>
                      </td>
                      <td className="px-3 py-1.5 border-r border-border-subtle text-ink-800 break-all">
                        {node.baselineType && node.baselineType !== 'missing' && (
                          <span className="mr-1.5 text-[12px] text-ink-500">({node.baselineType})</span>
                        )}
                        {node.baselineValue || '—'}
                      </td>
                      <td className="px-3 py-1.5 text-ink-800 break-all">
                        {node.targetType && node.targetType !== 'missing' && (
                          <span className="mr-1.5 text-[12px] text-ink-500">({node.targetType})</span>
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
          <div className="px-3.5 py-2 border-t border-border-subtle bg-surface-1 flex items-center justify-between text-[12px] text-ink-600">
            <span className="wb-num">
              已渐进渲染前 {treeLimit} / {visibleTreeNodes.length} 个结构节点
            </span>
            <button
              type="button"
              onClick={() => setTreeLimit((n) => Math.min(visibleTreeNodes.length, n + 300))}
              className="wb-btn-secondary h-7 px-2.5 text-[12px]"
            >
              加载更多 (+{Math.min(300, visibleTreeNodes.length - treeLimit)} 节点)
            </button>
          </div>
        )}
      </div>
    </div>
  );
};

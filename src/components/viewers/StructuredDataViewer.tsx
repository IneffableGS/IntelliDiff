import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertCircle,
  Braces,
  Check,
  Columns3,
  Copy,
  Download,
  FileCode2,
  Search,
  ShieldAlert,
  Table2,
} from 'lucide-react';
import type { UnifiedComparisonResult } from '../../types/unifiedCompare';
import { resolveCsvFocusPage } from '../../utils/multiFormatHelpers';
import {
  buildCsvRowDiffExport,
  buildStructuredTreeDiffCsv,
  countStructuredNodeStatuses,
  resolveChangedCsvColumns,
} from '../../utils/stage3DiffHelpers';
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
type NodeStatusFilter = 'all' | 'added' | 'removed' | 'modified' | 'type_changed';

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
  const [statusFilter, setStatusFilter] = useState<NodeStatusFilter>('all');
  const [onlyChangedCols, setOnlyChangedCols] = useState(false);
  const [query, setQuery] = useState('');
  const [csvPage, setCsvPage] = useState(0);
  const [treeLimit, setTreeLimit] = useState(300);
  const [copiedPath, setCopiedPath] = useState<string | null>(null);
  const contentRef = useRef<HTMLDivElement | null>(null);
  const CSV_PAGE_SIZE = 80;

  const sub = payload?.subformat ?? 'json';

  const statusCounts = useMemo(
    () => countStructuredNodeStatuses(payload?.treeNodes || []),
    [payload?.treeNodes]
  );

  const csvStats = useMemo(() => {
    const rows = payload?.previewRows || [];
    let added = 0;
    let removed = 0;
    let modified = 0;
    for (const r of rows) {
      if (r.status === 'added') added += 1;
      else if (r.status === 'removed') removed += 1;
      else if (r.status === 'modified') modified += 1;
    }
    const baseCols = new Set(payload?.baselineColumns || []);
    const targCols = new Set(payload?.targetColumns || []);
    const allCols = payload?.columns || [];
    const addedCols = allCols.filter((c) => !baseCols.has(c)).length;
    const removedCols = allCols.filter((c) => !targCols.has(c)).length;
    return { added, removed, modified, addedCols, removedCols };
  }, [payload?.previewRows, payload?.columns, payload?.baselineColumns, payload?.targetColumns]);

  const displayedCsvColumns = useMemo(() => {
    const allCols = payload?.columns || [];
    if (!onlyChangedCols) return allCols;
    return resolveChangedCsvColumns(
      allCols,
      payload?.baselineColumns || [],
      payload?.targetColumns || [],
      payload?.previewRows || []
    );
  }, [onlyChangedCols, payload?.columns, payload?.baselineColumns, payload?.targetColumns, payload?.previewRows]);

  const visibleTreeNodes = useMemo(() => {
    const nodes = payload?.treeNodes || [];
    const q = query.trim().toLowerCase();
    return nodes.filter((n) => {
      if (statusFilter !== 'all') {
        if (n.status !== statusFilter) return false;
      } else if (onlyChanges && n.status === 'equal') {
        return false;
      }
      if (!q) return true;
      return (
        n.path.toLowerCase().includes(q) ||
        (n.baselineValue || '').toLowerCase().includes(q) ||
        (n.targetValue || '').toLowerCase().includes(q)
      );
    });
  }, [payload?.treeNodes, onlyChanges, statusFilter, query]);

  const visibleCsvRows = useMemo(() => {
    const rows = payload?.previewRows || [];
    const q = query.trim().toLowerCase();
    return rows.filter((r) => {
      if (statusFilter !== 'all') {
        if (r.status !== statusFilter) return false;
      } else if (onlyChanges && r.status === 'equal') {
        return false;
      }
      if (!q) return true;
      if ((r.recordKey || '').toLowerCase().includes(q)) return true;
      const vals = [
        ...Object.values(r.baseline || {}),
        ...Object.values(r.target || {}),
      ];
      return vals.some((v) => String(v || '').toLowerCase().includes(q));
    });
  }, [payload?.previewRows, onlyChanges, statusFilter, query]);

  useEffect(() => {
    setTreeLimit(300);
    setCsvPage(0);
  }, [payload?.treeNodes, payload?.previewRows, onlyChanges, statusFilter, query]);

  useEffect(() => {
    setStatusFilter('all');
    setOnlyChangedCols(false);
  }, [result.taskId]);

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

  const handleCopyPath = async (e: React.MouseEvent, path: string) => {
    e.stopPropagation();
    try {
      await navigator.clipboard.writeText(path);
      setCopiedPath(path);
      window.setTimeout(() => setCopiedPath((cur) => (cur === path ? null : cur)), 1500);
    } catch {
      // Clipboard denied
    }
  };

  const handleExportDiffCsv = () => {
    const csvContent =
      sub === 'csv'
        ? buildCsvRowDiffExport(displayedCsvColumns, visibleCsvRows)
        : buildStructuredTreeDiffCsv(visibleTreeNodes);
    const blob = new Blob([csvContent], { type: 'text/csv;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `intellidiff-${sub}-diff-${result.taskId}.csv`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
  };

  const tabOptions: GlassRadioOption<StructuredTab>[] = [
    {
      value: 'structured',
      label: (
        <span className="inline-flex items-center gap-1.5">
          {sub === 'csv' ? <Table2 className="w-3.5 h-3.5" /> : <Braces className="w-3.5 h-3.5" />}
          {sub === 'csv' ? '表格对账视图 (CSV)' : `${sub.toUpperCase()} 语义树视图`}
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

  const filterPills: Array<{ id: NodeStatusFilter; label: string; count: number; tone: string }> =
    sub === 'csv'
      ? [
          { id: 'all', label: '全部', count: csvStats.added + csvStats.removed + csvStats.modified, tone: '' },
          { id: 'added', label: '新增行', count: csvStats.added, tone: 'text-success' },
          { id: 'removed', label: '删除行', count: csvStats.removed, tone: 'text-danger' },
          { id: 'modified', label: '修改行', count: csvStats.modified, tone: 'text-brand-700' },
        ]
      : [
          { id: 'all', label: '全部变更', count: statusCounts.changed, tone: '' },
          { id: 'added', label: '新增', count: statusCounts.added, tone: 'text-success' },
          { id: 'removed', label: '删除', count: statusCounts.removed, tone: 'text-danger' },
          { id: 'modified', label: '修改', count: statusCounts.modified, tone: 'text-brand-700' },
          { id: 'type_changed', label: '类型变更', count: statusCounts.typeChanged, tone: 'text-warning' },
        ];

  return (
    <div className="flex flex-col h-full bg-surface-0 rounded-none">
      {/* Top Subformat & Mode Bar */}
      <div className="px-3.5 py-2 border-b border-border-subtle bg-surface-1 flex items-center justify-between flex-wrap gap-2.5">
        <div className="flex items-center gap-2.5 flex-wrap">
          <GlassRadioGroup
            ariaLabel="结构化数据视图切换"
            value={tab}
            options={tabOptions}
            onChange={setTab}
          />
          {sub === 'csv' && (
            <span className="wb-mono text-[11.5px] text-ink-600">
              {payload.matchStrategy === 'primary_key'
                ? `主键 (${(payload.primaryKey || []).join(',')})`
                : '行位置对齐'}
              {(csvStats.addedCols > 0 || csvStats.removedCols > 0) && (
                <span className="ml-2">
                  列变更: <strong className="text-success">+{csvStats.addedCols}</strong> /{' '}
                  <strong className="text-danger">-{csvStats.removedCols}</strong>
                </span>
              )}
            </span>
          )}
          {sub === 'yaml' && payload.documentCount && (
            <span className="wb-mono wb-num text-[11.5px] text-ink-600">
              YAML 文档分段: {payload.documentCount.baseline} / {payload.documentCount.target}
            </span>
          )}
          {sub === 'xml' && <span className="wb-badge wb-badge-success">XXE/DTD 防护已启用</span>}
        </div>

        <div className="flex items-center gap-2 flex-wrap text-[12px] text-ink-600">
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

              {sub === 'csv' && (payload.columns?.length || 0) > 3 && (
                <button
                  type="button"
                  onClick={() => setOnlyChangedCols((v) => !v)}
                  className={`wb-btn-secondary h-7 px-2 text-[11.5px] inline-flex items-center gap-1 ${
                    onlyChangedCols ? 'is-active' : ''
                  }`}
                  title="仅展示发生差异或增删的列，适合宽表对账"
                >
                  <Columns3 className="w-3.5 h-3.5" />
                  <span>仅变更列 ({displayedCsvColumns.length}/{payload.columns?.length || 0})</span>
                </button>
              )}

              <button
                type="button"
                role="switch"
                aria-checked={onlyChanges}
                onClick={() => {
                  setOnlyChanges((v) => !v);
                  setStatusFilter('all');
                  setCsvPage(0);
                }}
                className={`wb-switch ${onlyChanges ? 'is-on' : ''}`}
              >
                <span className="wb-switch-knob" aria-hidden="true" />
                <span>{sub === 'csv' ? '仅差异行' : '仅差异节点'}</span>
              </button>

              <button
                type="button"
                onClick={handleExportDiffCsv}
                className="wb-btn-secondary h-7 px-2 text-[11.5px] inline-flex items-center gap-1"
                title="导出当前筛选结果为防公式注入的安全 CSV 差异表"
              >
                <Download className="w-3.5 h-3.5" />
                <span>导出差异 CSV</span>
              </button>
            </>
          )}
        </div>
      </div>

      {/* Interactive Schema & Diff Category Filter Strip */}
      {tab === 'structured' && (
        <div className="px-3.5 py-1.5 border-b border-border-subtle bg-surface-0 flex items-center justify-between flex-wrap gap-2 text-[11.5px]">
          <div className="flex items-center gap-1.5 flex-wrap">
            {filterPills.map((pill) => {
              const active = statusFilter === pill.id;
              return (
                <button
                  key={pill.id}
                  type="button"
                  onClick={() => setStatusFilter(pill.id)}
                  className={`px-2 py-0.5 rounded-[2px] border wb-mono wb-num transition-colors ${
                    active
                      ? 'border-brand-600 bg-brand-600 text-white font-medium'
                      : `border-border-subtle bg-surface-1 hover:border-brand-400 ${pill.tone || 'text-ink-700'}`
                  }`}
                >
                  {pill.label} ({pill.count})
                </button>
              );
            })}
          </div>
          <span className="wb-mono wb-num text-ink-500">
            {sub === 'csv'
              ? `当前匹配 ${visibleCsvRows.length} / ${payload.previewRows?.length || 0} 行`
              : `当前匹配 ${visibleTreeNodes.length} / ${statusCounts.total} 节点`}
          </span>
        </div>
      )}

      {dupCount > 0 && (
        <div className="px-3.5 py-1.5 bg-danger-soft/50 border-b border-danger-line text-[12px] text-danger flex items-center gap-1.5">
          <AlertCircle className="w-3.5 h-3.5 shrink-0" />
          <span>检测到 {dupCount} 处重复键风险（Fail-Closed 告警），请在右侧差异检视抽屉核查详情。</span>
        </div>
      )}

      {sub === 'csv' && formulaCellCount > 0 && (
        <div className="px-3.5 py-1.5 bg-danger-soft/45 border-b border-danger-line text-[12px] text-danger flex items-center gap-1.5">
          <ShieldAlert className="w-3.5 h-3.5 shrink-0" />
          <span>
            检测到 {formulaCellCount} 个包含电子表格公式前缀（= / + / - / @）的单元格，界面按纯文本展示且导出 CSV 时自动转义。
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
                    {displayedCsvColumns.map((col) => {
                      const inA = (payload.baselineColumns || []).includes(col);
                      const inB = (payload.targetColumns || []).includes(col);
                      return (
                        <th key={col} className="px-2.5 py-2 text-left border-r border-border-subtle whitespace-nowrap">
                          <span>{col}</span>
                          {!inA && <span className="ml-1 text-[11.5px] text-success">[+列]</span>}
                          {!inB && <span className="ml-1 text-[11.5px] text-danger">[-列]</span>}
                        </th>
                      );
                    })}
                  </tr>
                </thead>
                <tbody className="divide-y divide-border-subtle/60">
                  {pagedCsvRows.length === 0 ? (
                    <tr>
                      <td
                        colSpan={displayedCsvColumns.length + 2}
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
                          {displayedCsvColumns.map((col) => {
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
          /* JSON / XML / YAML Semantic Tree Table */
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
                      ? '当前筛选下无匹配节点（可切换筛选标签或关闭“仅差异节点”查看全量树）'
                      : '无可展开树节点（可能存在语法/安全错误，请切换“原始源码对比”或查看差异检视抽屉）'}
                  </td>
                </tr>
              ) : (
                renderedTreeNodes.map((node, idx) => {
                  const st = STATUS_STYLE[node.status] || STATUS_STYLE.equal;
                  const isHl = Boolean(highlightPath && node.path === highlightPath);
                  const isCopied = copiedPath === node.path;
                  return (
                    <tr
                      key={idx}
                      data-focused-path={isHl ? 'true' : undefined}
                      onClick={() => {
                        if (onSelectPath && node.status !== 'equal') {
                          onSelectPath(node.path);
                        }
                      }}
                      className={`group ${st.rowCls} ${
                        onSelectPath && node.status !== 'equal' ? 'cursor-pointer hover:brightness-[0.98]' : ''
                      } ${isHl ? 'outline outline-2 outline-brand-600 -outline-offset-2' : ''}`}
                    >
                      <td className="px-3 py-1.5 border-r border-border-subtle font-sans whitespace-nowrap">
                        <span className={st.badgeCls}>{st.label}</span>
                      </td>
                      <td className="px-3 py-1.5 border-r border-border-subtle text-ink-900 break-all">
                        <div className="flex items-start justify-between gap-1.5">
                          <div style={{ paddingLeft: `${Math.min(node.depth, 6) * 10}px` }}>
                            <span>{node.path}</span>
                            {node.namespaceUri && (
                              <span className="ml-1.5 text-[11.5px] text-ink-500">[{node.namespaceUri}]</span>
                            )}
                            {node.status === 'type_changed' && node.baselineType && node.targetType && (
                              <span className="ml-1.5 px-1 py-0.5 text-[11px] rounded-[2px] bg-warning-soft text-warning border border-warning-line font-sans">
                                {node.baselineType} → {node.targetType}
                              </span>
                            )}
                          </div>
                          <button
                            type="button"
                            onClick={(e) => void handleCopyPath(e, node.path)}
                            className="opacity-0 group-hover:opacity-100 focus:opacity-100 p-1 rounded hover:bg-surface-2 text-ink-500 hover:text-ink-900 shrink-0 transition-opacity"
                            title="复制路径"
                            aria-label={`复制路径 ${node.path}`}
                          >
                            {isCopied ? (
                              <Check className="w-3 h-3 text-success" />
                            ) : (
                              <Copy className="w-3 h-3" />
                            )}
                          </button>
                        </div>
                      </td>
                      <td className="px-3 py-1.5 border-r border-border-subtle text-ink-800 break-all">
                        {node.baselineType && node.baselineType !== 'missing' && (
                          <span className="mr-1.5 text-[11.5px] text-ink-500">({node.baselineType})</span>
                        )}
                        {node.baselineValue || '—'}
                      </td>
                      <td className="px-3 py-1.5 text-ink-800 break-all">
                        {node.targetType && node.targetType !== 'missing' && (
                          <span className="mr-1.5 text-[11.5px] text-ink-500">({node.targetType})</span>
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

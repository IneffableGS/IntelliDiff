import React, { useMemo, useState } from 'react';
import {
  Check,
  ChevronDown,
  ChevronRight,
  Code2,
  Copy,
  Download,
  FileJson,
  Maximize2,
  Minimize2,
  Search,
} from 'lucide-react';
import {
  ContractFieldDiff,
  PageLineDiff,
  ThreeWayFieldCheck,
  UploadedPdfDoc,
} from '../types/contract';
import { PdfCompareTask } from '../types/pdfCompare';
import { computeTaskElapsedMs } from '../utils/taskDuration';
import { GlassRadioGroup } from './GlassRadioGroup';

type JsonScope = 'full' | 'pages' | 'regions' | 'fields';
type JsonViewMode = 'tree' | 'raw';

export interface ComparisonJsonPanelProps {
  engineTask: PdfCompareTask | null;
  oldPdf: UploadedPdfDoc | null;
  newPdf: UploadedPdfDoc | null;
  checks: ThreeWayFieldCheck[];
  diffs: ContractFieldDiff[];
  lineDiffs: PageLineDiff[];
  compareDurationMs: number | null;
  defaultExpanded?: boolean;
}

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

function matchesQuery(value: unknown, query: string): boolean {
  if (!query) return true;
  const q = query.toLowerCase();
  if (value === null || value === undefined) return 'null'.includes(q);
  if (typeof value === 'string') return value.toLowerCase().includes(q);
  if (typeof value === 'number' || typeof value === 'boolean') {
    return String(value).toLowerCase().includes(q);
  }
  if (Array.isArray(value)) {
    return value.some((item) => matchesQuery(item, q));
  }
  if (typeof value === 'object') {
    return Object.entries(value as Record<string, unknown>).some(
      ([k, v]) => k.toLowerCase().includes(q) || matchesQuery(v, q)
    );
  }
  return false;
}

interface JsonTreeNodeProps {
  nodeKey?: string;
  value: unknown;
  path: string;
  depth: number;
  expandedSet: Set<string>;
  forceExpandAll: boolean | null;
  searchQuery: string;
  onToggle: (path: string) => void;
}

const JsonTreeNode: React.FC<JsonTreeNodeProps> = ({
  nodeKey,
  value,
  path,
  depth,
  expandedSet,
  forceExpandAll,
  searchQuery,
  onToggle,
}) => {
  const isArray = Array.isArray(value);
  const isObject = value !== null && typeof value === 'object' && !isArray;
  const isBranch = isArray || isObject;

  if (searchQuery && !matchesQuery(value, searchQuery) && !(nodeKey && nodeKey.toLowerCase().includes(searchQuery.toLowerCase()))) {
    return null;
  }

  const keyPrefix = nodeKey !== undefined ? (
    <span className="text-brand-700 font-medium">&quot;{nodeKey}&quot;: </span>
  ) : null;

  if (!isBranch) {
    let rendered: React.ReactNode;
    if (value === null || value === undefined) {
      rendered = <span className="text-ink-500">null</span>;
    } else if (typeof value === 'string') {
      rendered = <span className="text-ink-900 break-all">&quot;{value}&quot;</span>;
    } else if (typeof value === 'number') {
      rendered = <span className="text-brand-600 wb-num">{String(value)}</span>;
    } else if (typeof value === 'boolean') {
      rendered = (
        <span className={value ? 'text-success font-medium' : 'text-danger font-medium'}>
          {String(value)}
        </span>
      );
    } else {
      rendered = <span className="text-ink-800">{String(value)}</span>;
    }
    return (
      <div
        className="leading-6 hover:bg-surface-100/80 px-1.5"
        style={{ paddingLeft: `${depth * 16 + 18}px` }}
      >
        {keyPrefix}
        {rendered}
      </div>
    );
  }

  const entries: Array<[string, unknown]> = isArray
    ? (value as unknown[]).map((item, idx) => [String(idx), item])
    : Object.entries(value as Record<string, unknown>);

  const isExpanded = searchQuery
    ? true
    : forceExpandAll !== null
      ? forceExpandAll
      : expandedSet.has(path) || depth < 2;

  const openBracket = isArray ? '[' : '{';
  const closeBracket = isArray ? ']' : '}';

  return (
    <div>
      <button
        type="button"
        onClick={() => onToggle(path)}
        className="w-full text-left leading-6 hover:bg-surface-100/80 px-1.5 flex items-center gap-1 focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-brand-500"
        style={{ paddingLeft: `${depth * 16 + 2}px` }}
      >
        <span className="text-ink-400 shrink-0 w-3.5 inline-flex justify-center">
          {entries.length > 0 ? (
            isExpanded ? <ChevronDown className="w-3.5 h-3.5" /> : <ChevronRight className="w-3.5 h-3.5" />
          ) : null}
        </span>
        <span className="truncate">
          {keyPrefix}
          <span className="text-ink-500">{openBracket}</span>
          {!isExpanded && (
            <span className="text-ink-500 mx-1">
              {entries.length === 0
                ? ''
                : isArray
                  ? `${entries.length} 项`
                  : `${entries.length} 个字段`}
            </span>
          )}
          {(!isExpanded || entries.length === 0) && (
            <span className="text-ink-500">{closeBracket}</span>
          )}
        </span>
      </button>

      {isExpanded && entries.length > 0 && (
        <div>
          {entries.map(([k, v]) => (
            <JsonTreeNode
              key={`${path}.${k}`}
              nodeKey={isArray ? undefined : k}
              value={v}
              path={`${path}.${k}`}
              depth={depth + 1}
              expandedSet={expandedSet}
              forceExpandAll={forceExpandAll}
              searchQuery={searchQuery}
              onToggle={onToggle}
            />
          ))}
          <div
            className="leading-6 text-ink-500 px-1.5"
            style={{ paddingLeft: `${depth * 16 + 18}px` }}
          >
            {closeBracket}
          </div>
        </div>
      )}
    </div>
  );
};

export const ComparisonJsonPanel: React.FC<ComparisonJsonPanelProps> = ({
  engineTask,
  oldPdf,
  newPdf,
  checks,
  diffs,
  lineDiffs,
  compareDurationMs,
  defaultExpanded = false,
}) => {
  const [panelExpanded, setPanelExpanded] = useState(defaultExpanded);
  const [scope, setScope] = useState<JsonScope>('full');
  const [viewMode, setViewMode] = useState<JsonViewMode>('tree');
  const [searchQuery, setSearchQuery] = useState('');
  const [copied, setCopied] = useState(false);
  const [forceExpandAll, setForceExpandAll] = useState<boolean | null>(null);
  const [expandedSet, setExpandedSet] = useState<Set<string>>(() => new Set(['root']));

  const structuredPayload = useMemo(() => {
    const oldPageCount = engineTask?.oldFile?.pageCount ?? oldPdf?.pageCount ?? 0;
    const newPageCount = engineTask?.newFile?.pageCount ?? newPdf?.pageCount ?? 0;
    const maxPages = Math.max(oldPageCount, newPageCount);

    // Page-level structured comparison (real backend pageMatches + browser parsed per-page vector details)
    const pageLevel = Array.from({ length: maxPages }, (_, idx) => {
      const pageNumber = idx + 1;
      const backendMatch = engineTask?.pageMatches?.find(
        (m) => m.oldPage === pageNumber || m.newPage === pageNumber
      );
      const backendVisual = engineTask?.visualPages?.find(
        (v) => v.oldPage === pageNumber || v.newPage === pageNumber
      );
      const oldPageObj = oldPdf?.pages.find((p) => p.pageNumber === pageNumber);
      const newPageObj = newPdf?.pages.find((p) => p.pageNumber === pageNumber);
      const pageLineDiffs = lineDiffs.filter(
        (ld) => ld.pageNumber === pageNumber
      );
      const pageEngineDiffs = (engineTask?.diffs || []).filter(
        (d) => d.oldPage === pageNumber || d.newPage === pageNumber
      );

      return {
        pageNumber,
        relation: backendMatch?.relation ?? (oldPageObj && newPageObj ? 'matched' : oldPageObj ? 'deleted' : 'added'),
        oldPage: backendMatch?.oldPage ?? oldPageObj?.pageNumber ?? null,
        newPage: backendMatch?.newPage ?? newPageObj?.pageNumber ?? null,
        matchScore: backendMatch?.score ?? null,
        confident: backendMatch?.confident ?? false,
        needsReview: backendMatch?.needsReview ?? pageLineDiffs.length > 0,
        reason: backendMatch?.reason ?? '',
        oldPageSummary: oldPageObj
          ? {
              lineCount: oldPageObj.lines.length,
              charCount: oldPageObj.fullText.length,
              recognitionMode: oldPageObj.elements?.recognitionMode ?? 'VECTOR_TEXT',
              needsVisionOcr: Boolean(oldPageObj.elements?.needsVisionOcr),
            }
          : null,
        newPageSummary: newPageObj
          ? {
              lineCount: newPageObj.lines.length,
              charCount: newPageObj.fullText.length,
              recognitionMode: newPageObj.elements?.recognitionMode ?? 'VECTOR_TEXT',
              needsVisionOcr: Boolean(newPageObj.elements?.needsVisionOcr),
            }
          : null,
        engineDiffCount: pageEngineDiffs.length,
        browserLineDiffCount: pageLineDiffs.length,
        visualMetrics: backendVisual ?? null,
      };
    });

    // Region-level structured comparison (backend diffs/diffCards + browser line diffs + uninspectedRegions)
    const regionLevel = {
      engineDiffCount: engineTask?.diffs?.length ?? 0,
      diffCardCount: engineTask?.diffCards?.length ?? 0,
      browserLineDiffCount: lineDiffs.length,
      engineDiffs: (engineTask?.diffs || []).map((d) => ({
        id: d.id,
        diffType: d.diffType,
        risk: d.risk,
        noiseTier: d.noiseTier ?? null,
        confidence: d.confidence,
        needsReview: d.needsReview,
        oldPage: d.oldPage,
        newPage: d.newPage,
        oldText: d.oldText,
        newText: d.newText,
        oldBBox: d.oldBBox,
        newBBox: d.newBBox,
        oldBBoxPdf: d.oldBBoxPdf,
        newBBoxPdf: d.newBBoxPdf,
        method: d.method,
        evidence: d.evidence,
      })),
      diffCards: engineTask?.diffCards || [],
      browserVectorRegionDiffs: lineDiffs.map((ld, idx) => ({
        id: `line-${ld.pageNumber}-${ld.lineIndex}-${idx}`,
        pageNumber: ld.pageNumber,
        lineIndex: ld.lineIndex,
        diffType: ld.diffType,
        oldLine: ld.oldLine,
        newLine: ld.newLine,
      })),
      uninspectedRegions: engineTask?.uninspectedRegions || [],
    };

    // Field-level structured comparison (authoritative backend coreChecks + browser extracted field checks)
    const fieldLevel = {
      authoritativeSource:
        engineTask?.coreChecks && engineTask.coreChecks.length > 0
          ? 'backend_engine_core_checks'
          : 'browser_vector_field_reconciler',
      engineCoreChecks: engineTask?.coreChecks || [],
      reconciledFieldChecks: checks.map((c) => ({
        fieldKey: c.fieldKey,
        fieldLabel: c.fieldLabel,
        page: c.page,
        oldPage: c.oldPage ?? c.page,
        newPage: c.newPage ?? c.page,
        oldPdfValue: c.oldPdfValue,
        newPdfValue: c.newPdfValue,
        status: c.status,
        exempted: Boolean(c.exempted),
        exemptRuleName: c.exemptRuleName ?? null,
        exemptReason: c.exemptReason ?? null,
        note: c.note,
      })),
      activeFieldDiffs: diffs.map((d) => ({
        id: d.id,
        fieldKey: d.fieldKey,
        fieldLabel: d.fieldLabel,
        page: d.page,
        severity: d.severity,
        oldPlatformValue: d.oldPlatformValue,
        newPlatformValue: d.newPlatformValue,
        rootCause: d.rootCause,
      })),
    };

    const full = {
      taskId: engineTask?.id ?? null,
      status: engineTask?.status ?? (oldPdf && newPdf ? 'browser_local_only' : 'pending'),
      verdict: engineTask?.verdict ?? '需复核',
      verdictCode: engineTask?.verdictCode ?? null,
      verdictReasons: engineTask?.verdictReasons ?? [],
      engineVersion: engineTask?.engineVersion ?? 'browser-pdfjs-reconciler',
      visualAuditMode: engineTask?.visualAuditMode ?? 'native_roi_fast',
      documentType: engineTask?.documentType ?? 'generic_doc',
      policyInfo: engineTask?.policyInfo ?? null,
      documentIdentity: engineTask?.documentIdentity ?? null,
      statement: engineTask?.statement ?? '',
      createdAt: engineTask?.createdAt ?? null,
      finishedAt: engineTask?.finishedAt ?? null,
      durationMs: computeTaskElapsedMs({
        status: engineTask?.status,
        createdAt: engineTask?.createdAt,
        finishedAt: engineTask?.finishedAt,
        durationMs: engineTask?.durationMs ?? compareDurationMs,
      }),
      stageTimingsMs: engineTask?.stageTimingsMs ?? null,
      oldFile: engineTask?.oldFile ?? (oldPdf ? { name: oldPdf.fileName, size: oldPdf.fileSize, pageCount: oldPdf.pageCount } : null),
      newFile: engineTask?.newFile ?? (newPdf ? { name: newPdf.fileName, size: newPdf.fileSize, pageCount: newPdf.pageCount } : null),
      summary: engineTask?.summary ?? {
        oldPageCount,
        newPageCount,
        browserLineDiffCount: regionLevel.browserLineDiffCount,
        fieldCheckCount: checks.length,
        fieldDiffCount: diffs.length,
      },
      pages: pageLevel,
      regions: regionLevel,
      fields: fieldLevel,
      aiObservability: engineTask?.aiObservability ?? null,
      llmAssist: engineTask?.llmAssist ?? null,
      reviews: engineTask?.reviews ?? {},
      limitations: engineTask?.limitations ?? [],
    };

    return {
      full,
      pages: {
        totalPages: maxPages,
        oldPageCount,
        newPageCount,
        pages: pageLevel,
      },
      regions: regionLevel,
      fields: fieldLevel,
    };
  }, [engineTask, oldPdf, newPdf, checks, diffs, lineDiffs, compareDurationMs]);

  const activeJson = structuredPayload[scope];
  const formattedString = useMemo(() => JSON.stringify(activeJson, null, 2), [activeJson]);
  const jsonByteSize = useMemo(() => new Blob([formattedString]).size, [formattedString]);

  const handleTogglePath = (path: string) => {
    setForceExpandAll(null);
    setExpandedSet((prev) => {
      const next = new Set(prev);
      if (next.has(path)) {
        next.delete(path);
      } else {
        next.add(path);
      }
      return next;
    });
  };

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(formattedString);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1800);
    } catch {
      // Clipboard API may be blocked in restricted iframe; fallback textarea copy
      const ta = document.createElement('textarea');
      ta.value = formattedString;
      ta.style.position = 'fixed';
      ta.style.opacity = '0';
      document.body.appendChild(ta);
      ta.select();
      try {
        document.execCommand('copy');
        setCopied(true);
        window.setTimeout(() => setCopied(false), 1800);
      } finally {
        document.body.removeChild(ta);
      }
    }
  };

  const handleDownload = () => {
    const blob = new Blob([formattedString], { type: 'application/json;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    const safeId = (engineTask?.id || 'local-compare').replace(/[^a-zA-Z0-9_-]/g, '_');
    a.href = url;
    a.download = `pdf-compare-${safeId}-${scope}.json`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
  };

  const totalPages = structuredPayload.pages.totalPages;
  const totalRegions =
    structuredPayload.regions.engineDiffCount +
    structuredPayload.regions.browserLineDiffCount;
  const totalFields = Math.max(
    structuredPayload.fields.engineCoreChecks.length,
    structuredPayload.fields.reconciledFieldChecks.length
  );

  return (
    <section
      id="comparison-json-panel"
      aria-label="JSON 对比结果"
      data-expanded={panelExpanded ? 'true' : 'false'}
      className="glass-panel p-5 sm:p-6"
    >
      {/* Header & Collapse Toggle */}
      <div className="flex flex-wrap items-start justify-between gap-4">
        <button
          type="button"
          onClick={() => setPanelExpanded((v) => !v)}
          aria-expanded={panelExpanded}
          aria-controls="comparison-json-panel-body"
          data-panel-toggle="comparison-json"
          className="flex flex-1 min-w-0 items-start justify-between gap-4 text-left cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-500/40 rounded-[3px]"
        >
          <div className="space-y-1 min-w-0">
            <div className="flex flex-wrap items-center gap-2.5">
              <h2 className="wb-title">JSON 对比结果</h2>
              <span className="wb-badge wb-badge-neutral wb-mono text-[12px]">
                {engineTask?.id ? `任务 ${engineTask.id}` : '浏览器矢量比对快照'}
              </span>
              <span className="wb-badge wb-num text-[12px]">
                {totalPages} 页 · {totalRegions} 区域 · {totalFields} 字段 · {formatBytes(jsonByteSize)}
              </span>
            </div>
            <p className="wb-meta text-ink-600">
              真实汇总后端引擎任务响应与前端矢量逐页比对结构，支持页面级、区域级、字段级切换及格式化导出。
            </p>
          </div>

          <span className="wb-btn-secondary h-8 px-2.5 text-[12px] inline-flex items-center gap-1 shrink-0 pointer-events-none">
            <span>{panelExpanded ? '收起' : '展开详情'}</span>
            <ChevronDown
              className={`w-3.5 h-3.5 transition-transform duration-200 ${
                panelExpanded ? 'rotate-180' : ''
              }`}
            />
          </span>
        </button>
      </div>

      {panelExpanded && (
        <div
          id="comparison-json-panel-body"
          className="mt-5 pt-5 border-t border-border-subtle space-y-5"
        >
          {/* Action Toolbar */}
          <div className="flex flex-wrap items-center justify-end gap-2">
            <button
              type="button"
              className="wb-btn-secondary"
              onClick={() => setViewMode((m) => (m === 'tree' ? 'raw' : 'tree'))}
            >
              <Code2 className="w-3.5 h-3.5" />
              <span>{viewMode === 'tree' ? '源码视图' : '折叠树视图'}</span>
            </button>
            {viewMode === 'tree' && (
              <>
                <button
                  type="button"
                  className="wb-btn-secondary"
                  onClick={() => setForceExpandAll(true)}
                >
                  <Maximize2 className="w-3.5 h-3.5" />
                  <span>全部展开</span>
                </button>
                <button
                  type="button"
                  className="wb-btn-secondary"
                  onClick={() => {
                    setForceExpandAll(false);
                    setExpandedSet(new Set());
                  }}
                >
                  <Minimize2 className="w-3.5 h-3.5" />
                  <span>全部折叠</span>
                </button>
              </>
            )}
            <button type="button" className="wb-btn-secondary" onClick={handleCopy}>
              {copied ? <Check className="w-3.5 h-3.5 text-success" /> : <Copy className="w-3.5 h-3.5" />}
              <span>{copied ? '已复制' : '复制 JSON'}</span>
            </button>
            <button type="button" className="wb-btn-primary" onClick={handleDownload}>
              <Download className="w-3.5 h-3.5" />
              <span>下载 JSON</span>
            </button>
          </div>

          {/* 4-cell KPI summary strip */}
          <div className="wb-hairline-grid grid grid-cols-2 lg:grid-cols-4">
            <div className="wb-hairline-cell px-4 py-3.5 space-y-1">
              <div className="wb-meta">页面级覆盖</div>
              <div className="wb-kpi-value text-[20px] text-ink-900">{totalPages} 页</div>
              <div className="wb-meta wb-num text-ink-600">
                基准 {structuredPayload.pages.oldPageCount} 页 / 目标 {structuredPayload.pages.newPageCount} 页
              </div>
            </div>
            <div className="wb-hairline-cell px-4 py-3.5 space-y-1">
              <div className="wb-meta">区域级差异记录</div>
              <div className="wb-kpi-value text-[20px] text-ink-900">{totalRegions} 项</div>
              <div className="wb-meta wb-num text-ink-600">
                引擎 {structuredPayload.regions.engineDiffCount} · 矢量行 {structuredPayload.regions.browserLineDiffCount}
              </div>
            </div>
            <div className="wb-hairline-cell px-4 py-3.5 space-y-1">
              <div className="wb-meta">字段级核对项</div>
              <div className="wb-kpi-value text-[20px] text-ink-900">{totalFields} 项</div>
              <div className="wb-meta wb-num text-ink-600">
                差异 {diffs.length} 项 · 豁免 {checks.filter((c) => c.exempted).length} 项
              </div>
            </div>
            <div className="wb-hairline-cell px-4 py-3.5 space-y-1">
              <div className="wb-meta">当前视图 JSON 体积</div>
              <div className="wb-kpi-value text-[20px] text-ink-900">{formatBytes(jsonByteSize)}</div>
              <div className="wb-meta wb-mono text-ink-600">
                {formattedString.split('\n').length} 行
              </div>
            </div>
          </div>

          {/* Scope selector + search filter */}
          <div className="flex flex-wrap items-center justify-between gap-3">
            <GlassRadioGroup<JsonScope>
              ariaLabel="JSON 对比粒度筛选"
              value={scope}
              onChange={(next) => {
                setScope(next);
                setForceExpandAll(null);
              }}
              options={[
                { value: 'full', label: '完整 JSON' },
                { value: 'pages', label: `页面级 (${totalPages})` },
                { value: 'regions', label: `区域级 (${totalRegions})` },
                { value: 'fields', label: `字段级 (${totalFields})` },
              ]}
            />

            <div className="relative w-full sm:w-72">
              <Search className="w-3.5 h-3.5 text-ink-400 absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
              <input
                type="text"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="检索 JSON 键名或字段值..."
                className="wb-input pl-8 pr-3 py-1.5 text-[13px] w-full"
              />
            </div>
          </div>

          {/* JSON Content Viewport (inner scroll wrapper — never overflow directly on .glass-panel) */}
          <div className="wb-glass-well border border-surface-200/90 bg-white/85">
            <div className="max-h-[460px] overflow-auto p-3.5 wb-mono text-[12.5px]">
              {viewMode === 'tree' ? (
                <JsonTreeNode
                  value={activeJson}
                  path="root"
                  depth={0}
                  expandedSet={expandedSet}
                  forceExpandAll={forceExpandAll}
                  searchQuery={searchQuery.trim()}
                  onToggle={handleTogglePath}
                />
              ) : (
                <pre className="whitespace-pre-wrap break-all leading-6 text-ink-900">
                  {formattedString}
                </pre>
              )}
            </div>
          </div>
        </div>
      )}
    </section>
  );
};

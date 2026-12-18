import React, { useEffect, useMemo, useState } from 'react';
import {
  ChevronDown,
  ChevronUp,
  Download,
  FileJson,
  Search,
  AlertTriangle,
  CheckCircle2,
  ShieldAlert,
  Info,
} from 'lucide-react';
import type {
  UnifiedComparisonResult,
  UnifiedDifference,
  UnifiedReviewStatus,
} from '../../types/unifiedCompare';

interface UnifiedDiffInspectorProps {
  result: UnifiedComparisonResult;
  selectedDiffId: string | null;
  onSelectDiff: (diff: UnifiedDifference) => void;
  onReviewDiff: (diffId: string, status: UnifiedReviewStatus, note: string) => Promise<void>;
}

const SEVERITY_LABEL: Record<string, { text: string; cls: string }> = {
  critical: { text: '严重', cls: 'text-red-700 bg-red-50 border-red-200' },
  high: { text: '高', cls: 'text-amber-800 bg-amber-50 border-amber-200' },
  medium: { text: '中', cls: 'text-blue-700 bg-blue-50 border-blue-200' },
  low: { text: '低', cls: 'text-slate-700 bg-slate-100 border-slate-200' },
  info: { text: '提示', cls: 'text-slate-600 bg-slate-50 border-slate-200' },
};

const REVIEW_LABEL: Record<UnifiedReviewStatus, string> = {
  pending: '待复核',
  confirmed: '确认差异',
  false_positive: '误报',
  exempted: '豁免',
  ignored: '忽略',
};

function formatLocationBadge(diff: UnifiedDifference): string {
  const loc = diff.location;
  if (loc.path) return loc.path;
  if (loc.symbolName) return loc.lineStart ? `${loc.symbolName} · L${loc.lineStart}` : loc.symbolName;
  if (loc.rowIndex != null || loc.columnName) {
    return `R${loc.rowIndex ?? '-'} · ${loc.columnName || loc.recordKey || '-'}`;
  }
  if (loc.bbox && loc.bbox.length === 4) {
    return `[${Math.round(loc.bbox[0])}, ${Math.round(loc.bbox[1])}] ${Math.round(loc.bbox[2])}×${Math.round(loc.bbox[3])}`;
  }
  if (loc.lineStart != null) {
    return loc.lineEnd && loc.lineEnd !== loc.lineStart ? `L${loc.lineStart}–L${loc.lineEnd}` : `L${loc.lineStart}`;
  }
  return loc.regionLabel || '全局';
}

function downloadBlob(content: string, filename: string, mime: string): void {
  const blob = new Blob([content], { type: mime });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
}

function buildMarkdownReport(result: UnifiedComparisonResult): string {
  const lines: string[] = [
    `# 瑞智核芯 • 智核比对（IntelliDiff）多格式内容对比报告`,
    '',
    `- 任务编号: \`${result.taskId}\``,
    `- 格式族: \`${result.formatFamily}\` / 引擎: \`${result.engineId}@${result.engineVersion}\``,
    `- 基准文件: ${String(result.baselineArtifact?.name || '-')}`,
    `- 目标文件: ${String(result.targetArtifact?.name || '-')}`,
    `- 判定结论: **${result.verdictLabel} (${result.verdict})**`,
    `- 覆盖度: \`${result.coverage.completeness}\` (完整=${result.coverage.isComplete ? '是' : '否'})`,
    `- 说明: ${result.statement}`,
    '',
    `## 差异清单 (${result.differences.length} 项)`,
    '',
  ];
  result.differences.forEach((d, idx) => {
    lines.push(
      `### ${idx + 1}. [${d.severity.toUpperCase()}] ${d.title}`,
      `- 定位: \`${formatLocationBadge(d)}\` | 类型: \`${d.category}/${d.changeType}\` | 复核: \`${REVIEW_LABEL[d.reviewStatus] || d.reviewStatus}\``,
      `- 描述: ${d.description}`,
      d.baselineValue ? `- 基准值: \`${d.baselineValue.replace(/\n/g, ' ').slice(0, 200)}\`` : '- 基准值: (空)',
      d.targetValue ? `- 目标值: \`${d.targetValue.replace(/\n/g, ' ').slice(0, 200)}\`` : '- 目标值: (空)',
      ''
    );
  });
  return lines.join('\n');
}

export const UnifiedDiffInspector: React.FC<UnifiedDiffInspectorProps> = ({
  result,
  selectedDiffId,
  onSelectDiff,
  onReviewDiff,
}) => {
  const [search, setSearch] = useState('');
  const [categoryFilter, setCategoryFilter] = useState('all');
  const [severityFilter, setSeverityFilter] = useState('all');
  const [reviewNoteDraft, setReviewNoteDraft] = useState('');
  const [savingReview, setSavingReview] = useState(false);
  const [visibleDiffCount, setVisibleDiffCount] = useState(150);

  const categories = useMemo(() => {
    const set = new Set<string>();
    result.differences.forEach((d) => set.add(d.category));
    return Array.from(set);
  }, [result.differences]);

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    return result.differences.filter((d) => {
      if (categoryFilter !== 'all' && d.category !== categoryFilter) return false;
      if (severityFilter !== 'all' && d.severity !== severityFilter) return false;
      if (!q) return true;
      return (
        d.title.toLowerCase().includes(q) ||
        d.description.toLowerCase().includes(q) ||
        d.baselineValue.toLowerCase().includes(q) ||
        d.targetValue.toLowerCase().includes(q) ||
        formatLocationBadge(d).toLowerCase().includes(q)
      );
    });
  }, [result.differences, search, categoryFilter, severityFilter]);

  const activeIndex = useMemo(
    () => filtered.findIndex((d) => d.diffId === selectedDiffId),
    [filtered, selectedDiffId]
  );

  useEffect(() => {
    setVisibleDiffCount(150);
  }, [result.taskId, search, categoryFilter, severityFilter]);

  useEffect(() => {
    if (activeIndex >= visibleDiffCount) {
      setVisibleDiffCount(Math.min(filtered.length, activeIndex + 60));
    }
  }, [activeIndex, visibleDiffCount, filtered.length]);

  const renderedDiffs = useMemo(
    () => filtered.slice(0, visibleDiffCount),
    [filtered, visibleDiffCount]
  );

  const activeDiff = activeIndex >= 0 ? filtered[activeIndex] : filtered[0] ?? null;

  const jumpBy = (delta: number) => {
    if (!filtered.length) return;
    const base = activeIndex >= 0 ? activeIndex : 0;
    const nextIdx = (base + delta + filtered.length) % filtered.length;
    onSelectDiff(filtered[nextIdx]);
  };

  const handleReview = async (status: UnifiedReviewStatus) => {
    if (!activeDiff || savingReview) return;
    setSavingReview(true);
    try {
      await onReviewDiff(activeDiff.diffId, status, reviewNoteDraft || activeDiff.reviewNote || '');
      setReviewNoteDraft('');
    } finally {
      setSavingReview(false);
    }
  };

  const verdictStyle =
    result.verdict === 'PASS'
      ? 'border-emerald-200 bg-emerald-50/70 text-emerald-900'
      : result.verdict === 'FAIL'
        ? 'border-red-200 bg-red-50/70 text-red-900'
        : 'border-amber-200 bg-amber-50/70 text-amber-900';

  return (
    <aside className="flex flex-col h-full border-l border-slate-200 bg-white rounded-none w-full lg:w-[340px] shrink-0">
      {/* Verdict & Coverage Summary Header */}
      <div className={`px-3.5 py-3 border-b ${verdictStyle}`}>
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-1.5 font-semibold text-[13px]">
            {result.verdict === 'PASS' ? (
              <CheckCircle2 className="w-4 h-4 text-emerald-600 shrink-0" />
            ) : result.verdict === 'FAIL' ? (
              <AlertTriangle className="w-4 h-4 text-red-600 shrink-0" />
            ) : (
              <ShieldAlert className="w-4 h-4 text-amber-600 shrink-0" />
            )}
            <span>判定：{result.verdictLabel}</span>
          </div>
          <span className="font-mono text-[12px] tabular-nums opacity-80">
            {result.differences.length} 项差异
          </span>
        </div>
        <p className="text-[12px] mt-1 leading-snug opacity-90">{result.statement}</p>
        <div className="mt-2 flex items-center justify-between text-[12px] font-mono tabular-nums opacity-80">
          <span>覆盖度: {result.coverage.completeness}</span>
          <span>{result.engineId}@{result.engineVersion}</span>
        </div>
        {result.coverage.uninspectedRegions.length > 0 && (
          <div className="mt-1.5 text-[12px] border border-amber-300 bg-amber-50 rounded-[2px] px-2 py-1 text-amber-900">
            未完整检视区域：{result.coverage.uninspectedRegions.length} 处（已触发 Fail-Closed 保护）
          </div>
        )}
      </div>

      {/* Filter & Navigation Bar */}
      <div className="p-2.5 border-b border-slate-200 space-y-2 bg-slate-50/60">
        <div className="relative">
          <Search className="w-3.5 h-3.5 text-slate-400 absolute left-2.5 top-1/2 -translate-y-1/2" />
          <input
            type="text"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="搜索差异路径、内容或说明..."
            className="w-full pl-8 pr-2.5 py-1.5 text-[12px] border border-slate-200 bg-white rounded-[3px] focus:outline-none focus:border-[#2563eb]"
          />
        </div>
        <div className="flex items-center gap-1.5">
          <select
            value={categoryFilter}
            onChange={(e) => setCategoryFilter(e.target.value)}
            className="flex-1 text-[12px] px-2 py-1 border border-slate-200 bg-white rounded-[3px] text-slate-700"
          >
            <option value="all">全部类别 ({result.differences.length})</option>
            {categories.map((cat) => (
              <option key={cat} value={cat}>
                {cat}
              </option>
            ))}
          </select>
          <select
            value={severityFilter}
            onChange={(e) => setSeverityFilter(e.target.value)}
            className="w-24 text-[12px] px-2 py-1 border border-slate-200 bg-white rounded-[3px] text-slate-700"
          >
            <option value="all">全部级别</option>
            <option value="critical">严重</option>
            <option value="high">高</option>
            <option value="medium">中</option>
            <option value="low">低</option>
            <option value="info">提示</option>
          </select>
          <div className="flex items-center border border-slate-200 bg-white rounded-[3px] overflow-hidden">
            <button
              type="button"
              onClick={() => jumpBy(-1)}
              disabled={!filtered.length}
              title="上一处差异"
              className="p-1 hover:bg-slate-100 disabled:opacity-40"
            >
              <ChevronUp className="w-3.5 h-3.5 text-slate-700" />
            </button>
            <button
              type="button"
              onClick={() => jumpBy(1)}
              disabled={!filtered.length}
              title="下一处差异"
              className="p-1 border-l border-slate-200 hover:bg-slate-100 disabled:opacity-40"
            >
              <ChevronDown className="w-3.5 h-3.5 text-slate-700" />
            </button>
          </div>
        </div>
      </div>

      {/* Differences List */}
      <div className="flex-1 overflow-y-auto divide-y divide-slate-100">
        {filtered.length === 0 ? (
          <div className="p-6 text-center text-[12px] text-slate-500">
            <Info className="w-5 h-5 mx-auto mb-1.5 text-slate-400" />
            {result.differences.length === 0 ? '未检测到任何差异项' : '当前筛选条件下无匹配差异'}
          </div>
        ) : (
          <>
            {renderedDiffs.map((diff) => {
              const isSelected = activeDiff?.diffId === diff.diffId;
              const sev = SEVERITY_LABEL[diff.severity] || SEVERITY_LABEL.medium;
              return (
                <button
                  key={diff.diffId}
                  type="button"
                  onClick={() => onSelectDiff(diff)}
                  className={`w-full text-left px-3 py-2.5 transition-colors block ${
                    isSelected
                      ? 'bg-blue-50/70 border-l-2 border-l-[#2563eb]'
                      : 'hover:bg-slate-50 border-l-2 border-l-transparent'
                  }`}
                >
                  <div className="flex items-center justify-between gap-2 mb-1">
                    <span className={`text-[12px] font-medium px-1.5 py-0.5 border rounded-[2px] ${sev.cls}`}>
                      {sev.text} · {diff.category}
                    </span>
                    <span className="text-[12px] font-mono text-slate-500 truncate max-w-[140px]">
                      {formatLocationBadge(diff)}
                    </span>
                  </div>
                  <div className="text-[12.5px] font-medium text-slate-900 leading-snug line-clamp-2">
                    {diff.title}
                  </div>
                  <div className="mt-1 flex items-center justify-between text-[12px] text-slate-500">
                    <span className="truncate">{diff.changeType}</span>
                    <span className="font-mono text-[12px] text-slate-600">
                      {REVIEW_LABEL[diff.reviewStatus] || diff.reviewStatus}
                    </span>
                  </div>
                </button>
              );
            })}
            {filtered.length > visibleDiffCount && (
              <div className="p-2.5 text-center bg-slate-50">
                <button
                  type="button"
                  onClick={() => setVisibleDiffCount((c) => Math.min(filtered.length, c + 150))}
                  className="w-full py-1.5 text-[12px] font-medium text-slate-700 border border-slate-200 bg-white hover:border-[#2563eb] hover:text-[#2563eb] rounded-[3px]"
                >
                  展开更多差异（已展示 {visibleDiffCount} / {filtered.length}）
                </button>
              </div>
            )}
          </>
        )}
      </div>

      {/* Selected Diff Detail & Manual Review Bar */}
      {activeDiff && (
        <div className="border-t border-slate-200 bg-slate-50 p-3 space-y-2">
          <div className="flex items-center justify-between text-[12px] text-slate-600">
            <span className="font-semibold text-slate-800">差异详情与复核</span>
            <span className="font-mono text-[12px]">{activeDiff.provenance.detector}</span>
          </div>
          <p className="text-[12px] text-slate-700 leading-relaxed">{activeDiff.description}</p>
          <div className="grid grid-cols-2 gap-1.5 text-[12px] font-mono">
            <div className="p-1.5 rounded-[3px] bg-red-50/60 border border-red-200/80 overflow-x-auto">
              <div className="text-[12px] text-red-700 font-sans mb-0.5">基准值</div>
              <div className="text-slate-800 break-all max-h-16 overflow-y-auto">
                {activeDiff.baselineValue || '（空）'}
              </div>
            </div>
            <div className="p-1.5 rounded-[3px] bg-emerald-50/60 border border-emerald-200/80 overflow-x-auto">
              <div className="text-[12px] text-emerald-700 font-sans mb-0.5">目标值</div>
              <div className="text-slate-800 break-all max-h-16 overflow-y-auto">
                {activeDiff.targetValue || '（空）'}
              </div>
            </div>
          </div>
          <input
            type="text"
            value={reviewNoteDraft}
            onChange={(e) => setReviewNoteDraft(e.target.value)}
            placeholder={activeDiff.reviewNote || '填写复核备注（可选）...'}
            className="w-full px-2.5 py-1.5 text-[12px] border border-slate-200 bg-white rounded-[3px] focus:outline-none focus:border-[#2563eb]"
          />
          <div className="grid grid-cols-4 gap-1">
            {(
              [
                ['confirmed', '确认'],
                ['false_positive', '误报'],
                ['exempted', '豁免'],
                ['pending', '重置'],
              ] as Array<[UnifiedReviewStatus, string]>
            ).map(([st, label]) => (
              <button
                key={st}
                type="button"
                disabled={savingReview}
                onClick={() => void handleReview(st)}
                className={`py-1 text-[12px] border rounded-[3px] font-medium transition-colors ${
                  activeDiff.reviewStatus === st
                    ? 'bg-[#2563eb] text-white border-[#2563eb]'
                    : 'bg-white text-slate-700 border-slate-200 hover:bg-slate-100'
                }`}
              >
                {label}
              </button>
            ))}
          </div>
        </div>
      )}

      {/* Export Footer */}
      <div className="px-3 py-2 border-t border-slate-200 bg-white flex items-center justify-between gap-2">
        <button
          type="button"
          onClick={() =>
            downloadBlob(
              JSON.stringify(result, null, 2),
              `intellidiff-${result.formatFamily}-${result.taskId}.json`,
              'application/json;charset=utf-8'
            )
          }
          className="flex-1 inline-flex items-center justify-center gap-1.5 px-2.5 py-1.5 text-[12px] font-medium border border-slate-200 bg-white hover:bg-slate-50 text-slate-700 rounded-[3px] transition-colors"
        >
          <FileJson className="w-3.5 h-3.5" />
          导出 JSON
        </button>
        <button
          type="button"
          onClick={() =>
            downloadBlob(
              buildMarkdownReport(result),
              `intellidiff-${result.formatFamily}-${result.taskId}.md`,
              'text/markdown;charset=utf-8'
            )
          }
          className="flex-1 inline-flex items-center justify-center gap-1.5 px-2.5 py-1.5 text-[12px] font-medium border border-[#2563eb] bg-[#2563eb] hover:bg-blue-700 text-white rounded-[3px] transition-colors"
        >
          <Download className="w-3.5 h-3.5" />
          导出报告
        </button>
      </div>
    </aside>
  );
};

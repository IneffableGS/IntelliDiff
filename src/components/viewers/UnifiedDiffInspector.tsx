import React, { useEffect, useMemo, useState } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Download,
  FileJson,
  Info,
  Search,
  ShieldAlert,
} from 'lucide-react';
import type {
  UnifiedComparisonResult,
  UnifiedDifference,
  UnifiedReviewStatus,
} from '../../types/unifiedCompare';
import {
  getVerdictStyleTokens,
  translateChangeType,
  translateDiffCategory,
} from '../../utils/multiFormatHelpers';

interface UnifiedDiffInspectorProps {
  result: UnifiedComparisonResult;
  selectedDiffId: string | null;
  onSelectDiff: (diff: UnifiedDifference) => void;
  onReviewDiff: (diffId: string, status: UnifiedReviewStatus, note: string) => Promise<void>;
}

const SEVERITY_LABEL: Record<string, { text: string; badgeCls: string }> = {
  critical: { text: '严重', badgeCls: 'wb-badge wb-badge-danger' },
  high: { text: '高', badgeCls: 'wb-badge wb-badge-warning' },
  medium: { text: '中', badgeCls: 'wb-badge wb-badge-brand' },
  low: { text: '低', badgeCls: 'wb-badge' },
  info: { text: '提示', badgeCls: 'wb-badge' },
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
      `- 定位: \`${formatLocationBadge(d)}\` | 类型: \`${translateDiffCategory(d.category)}/${translateChangeType(d.changeType)}\` | 复核: \`${REVIEW_LABEL[d.reviewStatus] || d.reviewStatus}\``,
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
  const [reviewFilter, setReviewFilter] = useState<'all' | 'pending' | 'confirmed' | 'exempted'>('all');
  const [reviewNoteDraft, setReviewNoteDraft] = useState('');
  const [savingReview, setSavingReview] = useState(false);
  const [reviewError, setReviewError] = useState<string | null>(null);
  const [visibleDiffCount, setVisibleDiffCount] = useState(150);

  const categories = useMemo(() => {
    const set = new Set<string>();
    result.differences.forEach((d) => set.add(d.category));
    return Array.from(set);
  }, [result.differences]);

  const reviewedCount = useMemo(
    () => result.differences.filter((d) => d.reviewStatus !== 'pending').length,
    [result.differences]
  );

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    return result.differences.filter((d) => {
      if (categoryFilter !== 'all' && d.category !== categoryFilter) return false;
      if (severityFilter !== 'all' && d.severity !== severityFilter) return false;
      if (reviewFilter === 'pending' && d.reviewStatus !== 'pending') return false;
      if (reviewFilter === 'confirmed' && d.reviewStatus !== 'confirmed') return false;
      if (
        reviewFilter === 'exempted' &&
        d.reviewStatus !== 'exempted' &&
        d.reviewStatus !== 'false_positive' &&
        d.reviewStatus !== 'ignored'
      ) {
        return false;
      }
      if (!q) return true;
      return (
        d.title.toLowerCase().includes(q) ||
        d.description.toLowerCase().includes(q) ||
        d.baselineValue.toLowerCase().includes(q) ||
        d.targetValue.toLowerCase().includes(q) ||
        formatLocationBadge(d).toLowerCase().includes(q)
      );
    });
  }, [result.differences, search, categoryFilter, severityFilter, reviewFilter]);

  const activeIndex = useMemo(
    () => filtered.findIndex((d) => d.diffId === selectedDiffId),
    [filtered, selectedDiffId]
  );

  useEffect(() => {
    setVisibleDiffCount(150);
  }, [result.taskId, search, categoryFilter, severityFilter, reviewFilter]);

  useEffect(() => {
    setReviewError(null);
  }, [selectedDiffId, result.taskId]);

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
    setReviewError(null);
    try {
      await onReviewDiff(activeDiff.diffId, status, reviewNoteDraft || activeDiff.reviewNote || '');
      setReviewNoteDraft('');
    } catch (err) {
      setReviewError(err instanceof Error ? err.message : '复核状态保存失败，请重试');
    } finally {
      setSavingReview(false);
    }
  };

  const verdictTokens = getVerdictStyleTokens(result.verdict);

  return (
    <aside className="flex flex-col h-full w-full bg-surface-0 rounded-none">
      {/* Verdict & Coverage Summary Header */}
      <div className={`px-3.5 py-3 border-b ${verdictTokens.panelCls}`}>
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-1.5 font-semibold text-[13px] text-ink-900">
            {result.verdict === 'PASS' ? (
              <CheckCircle2 className="w-4 h-4 text-success shrink-0" />
            ) : result.verdict === 'FAIL' ? (
              <AlertTriangle className="w-4 h-4 text-danger shrink-0" />
            ) : (
              <ShieldAlert className="w-4 h-4 text-danger shrink-0" />
            )}
            <span>判定：{result.verdictLabel}</span>
          </div>
          <span className="wb-mono wb-num text-[12px] text-ink-700">
            {result.differences.length} 项差异
          </span>
        </div>
        <p className="text-[12px] mt-1 leading-snug text-ink-700">{result.statement}</p>
        <div className="mt-2 flex items-center justify-between text-[12px] wb-mono wb-num text-ink-600">
          <span>
            已复核 {reviewedCount} / {result.differences.length}
          </span>
          <span>覆盖度: {result.coverage.completeness}</span>
        </div>
        {result.coverage.uninspectedRegions.length > 0 && (
          <div className="mt-2 text-[12px] border border-danger-line bg-danger-soft/75 rounded-[2px] px-2 py-1 text-danger">
            未完整检视区域：{result.coverage.uninspectedRegions.length} 处（已触发 Fail-Closed 保护）
          </div>
        )}
      </div>

      {/* Filter & Navigation Bar */}
      <div className="p-2.5 border-b border-border-subtle space-y-2 bg-surface-1">
        <div className="relative">
          <Search className="w-3.5 h-3.5 text-ink-400 absolute left-2.5 top-1/2 -translate-y-1/2 pointer-events-none" />
          <input
            type="text"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="搜索差异路径、内容或说明..."
            className="wb-input w-full pl-8 pr-2.5 py-1.5 text-[12px]"
          />
        </div>
        <div className="flex items-center gap-1.5">
          <select
            value={categoryFilter}
            onChange={(e) => setCategoryFilter(e.target.value)}
            aria-label="按差异类别筛选"
            className="wb-input flex-1 text-[12px] px-2 py-1 min-w-0"
          >
            <option value="all">全部类别 ({result.differences.length})</option>
            {categories.map((cat) => (
              <option key={cat} value={cat}>
                {translateDiffCategory(cat)}
              </option>
            ))}
          </select>
          <select
            value={severityFilter}
            onChange={(e) => setSeverityFilter(e.target.value)}
            aria-label="按严重级别筛选"
            className="wb-input w-24 text-[12px] px-2 py-1"
          >
            <option value="all">全部级别</option>
            <option value="critical">严重</option>
            <option value="high">高</option>
            <option value="medium">中</option>
            <option value="low">低</option>
            <option value="info">提示</option>
          </select>
          <div className="flex items-center border border-border-subtle bg-surface-0 rounded-[3px] overflow-hidden shrink-0">
            <button
              type="button"
              onClick={() => jumpBy(-1)}
              disabled={!filtered.length}
              title="上一处差异 (Alt+↑)"
              aria-label="上一处差异"
              className="p-1.5 hover:bg-surface-2 disabled:opacity-40 transition-colors"
            >
              <ChevronUp className="w-3.5 h-3.5 text-ink-700" />
            </button>
            <button
              type="button"
              onClick={() => jumpBy(1)}
              disabled={!filtered.length}
              title="下一处差异 (Alt+↓)"
              aria-label="下一处差异"
              className="p-1.5 border-l border-border-subtle hover:bg-surface-2 disabled:opacity-40 transition-colors"
            >
              <ChevronDown className="w-3.5 h-3.5 text-ink-700" />
            </button>
          </div>
        </div>
        {/* Review Status Filter Pills */}
        <div className="flex items-center gap-1 text-[12px]">
          {(
            [
              ['all', '全部'],
              ['pending', '待复核'],
              ['confirmed', '已确认'],
              ['exempted', '已豁免/误报'],
            ] as const
          ).map(([val, label]) => (
            <button
              key={val}
              type="button"
              onClick={() => setReviewFilter(val)}
              className={`px-2 py-0.5 rounded-[2px] border text-[12px] transition-colors ${
                reviewFilter === val
                  ? 'bg-brand-600 text-white border-brand-600 font-medium'
                  : 'bg-surface-0 text-ink-600 border-border-subtle hover:border-border-strong hover:text-ink-900'
              }`}
            >
              {label}
            </button>
          ))}
        </div>
      </div>

      {/* Differences List */}
      <div className="flex-1 overflow-y-auto divide-y divide-border-subtle/60">
        {filtered.length === 0 ? (
          <div className="p-6 text-center text-[12px] text-ink-500">
            <Info className="w-5 h-5 mx-auto mb-1.5 text-ink-400" />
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
                      ? 'bg-brand-50/75 border-l-2 border-l-brand-600'
                      : 'hover:bg-surface-1 border-l-2 border-l-transparent'
                  }`}
                >
                  <div className="flex items-center justify-between gap-2 mb-1">
                    <span className={sev.badgeCls}>
                      {sev.text} · {translateDiffCategory(diff.category)}
                    </span>
                    <span className="text-[12px] wb-mono text-ink-500 truncate max-w-[140px]">
                      {formatLocationBadge(diff)}
                    </span>
                  </div>
                  <div className="text-[12.5px] font-medium text-ink-900 leading-snug line-clamp-2">
                    {diff.title}
                  </div>
                  <div className="mt-1 flex items-center justify-between text-[12px] text-ink-500">
                    <span className="truncate">{translateChangeType(diff.changeType)}</span>
                    <span className="wb-mono text-[12px] text-ink-600">
                      {REVIEW_LABEL[diff.reviewStatus] || diff.reviewStatus}
                    </span>
                  </div>
                </button>
              );
            })}
            {filtered.length > visibleDiffCount && (
              <div className="p-2.5 text-center bg-surface-1">
                <button
                  type="button"
                  onClick={() => setVisibleDiffCount((c) => Math.min(filtered.length, c + 150))}
                  className="wb-btn-secondary w-full py-1.5 text-[12px]"
                >
                  展开更多差异（已展示 {visibleDiffCount} / {filtered.length}）
                </button>
              </div>
            )}
          </>
        )}
      </div>

      {/* Selected Diff Detail & Manual Review Bar — Neutral Dual-Side Cards per DESIGN.md */}
      {activeDiff && (
        <div className="border-t border-border-subtle bg-surface-1 p-3 space-y-2">
          <div className="flex items-center justify-between text-[12px] text-ink-600">
            <span className="font-semibold text-ink-900">差异详情与复核</span>
            <span className="wb-mono text-[12px] text-ink-500">{activeDiff.provenance.detector}</span>
          </div>
          <p className="text-[12px] text-ink-700 leading-relaxed">{activeDiff.description}</p>
          <div className="space-y-1.5 text-[12px] wb-mono">
            <div className="p-2 rounded-[2px] bg-surface-0 border border-border-subtle overflow-x-auto">
              <div className="text-[12px] text-ink-500 font-sans mb-0.5">基准值（旧版 / 源）</div>
              <div className="text-ink-900 break-all max-h-16 overflow-y-auto">
                {activeDiff.baselineValue || '（空）'}
              </div>
            </div>
            <div className="p-2 rounded-[2px] bg-surface-0 border border-border-subtle overflow-x-auto">
              <div className="text-[12px] text-ink-500 font-sans mb-0.5">目标值（新版 / 待核）</div>
              <div className="text-ink-900 break-all max-h-16 overflow-y-auto">
                {activeDiff.targetValue || '（空）'}
              </div>
            </div>
          </div>
          <input
            type="text"
            value={reviewNoteDraft}
            onChange={(e) => setReviewNoteDraft(e.target.value)}
            placeholder={activeDiff.reviewNote || '填写复核备注（可选）...'}
            className="wb-input w-full px-2.5 py-1.5 text-[12px]"
          />
          {reviewError && (
            <div className="px-2 py-1 text-[12px] text-danger bg-danger-soft/75 border border-danger-line rounded-[2px]">
              {reviewError}
            </div>
          )}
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
                className={`py-1 text-[12px] border rounded-[3px] font-medium transition-colors disabled:opacity-50 ${
                  activeDiff.reviewStatus === st
                    ? 'bg-brand-600 text-white border-brand-600'
                    : 'bg-surface-0 text-ink-700 border-border-subtle hover:bg-surface-2'
                }`}
              >
                {label}
              </button>
            ))}
          </div>
        </div>
      )}

      {/* Export Footer */}
      <div className="px-3 py-2 border-t border-border-subtle bg-surface-0 flex items-center justify-between gap-2">
        <button
          type="button"
          onClick={() =>
            downloadBlob(
              JSON.stringify(result, null, 2),
              `intellidiff-${result.formatFamily}-${result.taskId}.json`,
              'application/json;charset=utf-8'
            )
          }
          className="wb-btn-secondary flex-1 h-8 inline-flex items-center justify-center gap-1.5 text-[12px]"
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
          className="wb-btn-primary flex-1 h-8 inline-flex items-center justify-center gap-1.5 text-[12px]"
        >
          <Download className="w-3.5 h-3.5" />
          导出报告
        </button>
      </div>
    </aside>
  );
};

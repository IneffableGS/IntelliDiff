import type { AlignedLineRow } from '../types/unifiedCompare';

export interface FoldedCodeRegion {
  kind: 'folded';
  id: string;
  startIndex: number;
  endIndex: number;
  hiddenCount: number;
  baselineStart: number | null;
  targetStart: number | null;
}

export interface VisibleCodeRow {
  kind: 'row';
  rowIndex: number;
  row: AlignedLineRow;
  effectiveType: AlignedLineRow['type'];
}

export type CodeDiffDisplayItem = VisibleCodeRow | FoldedCodeRegion;

export interface CodeMinimapSegment {
  bucketIndex: number;
  type: 'equal' | 'insert' | 'delete' | 'replace';
  jumpLine: number | null;
  rowIndex: number;
}

/**
 * Determine effective visual diff type for a row, optionally ignoring pure-whitespace differences.
 */
export function resolveEffectiveRowType(
  row: AlignedLineRow,
  ignoreWhitespace: boolean
): AlignedLineRow['type'] {
  if (!ignoreWhitespace || row.type === 'equal') return row.type;
  if (row.type === 'replace') {
    const baseNorm = (row.baselineText || '').replace(/\s+/g, '');
    const targNorm = (row.targetText || '').replace(/\s+/g, '');
    if (baseNorm === targNorm) return 'equal';
  }
  return row.type;
}

/**
 * Fold long runs of unchanged code rows into expandable regions (GitHub PR / VS Code style).
 */
export function foldUnchangedCodeRows(
  rows: ReadonlyArray<AlignedLineRow>,
  options?: {
    enabled?: boolean;
    contextLines?: number;
    ignoreWhitespace?: boolean;
    expandedRegionIds?: ReadonlySet<string>;
  }
): CodeDiffDisplayItem[] {
  const enabled = options?.enabled ?? true;
  const contextLines = Math.max(0, options?.contextLines ?? 3);
  const ignoreWhitespace = options?.ignoreWhitespace ?? false;
  const expanded = options?.expandedRegionIds ?? new Set<string>();

  const effectiveTypes = rows.map((row) => resolveEffectiveRowType(row, ignoreWhitespace));

  if (!enabled || rows.length === 0) {
    return rows.map((row, rowIndex) => ({
      kind: 'row',
      rowIndex,
      row,
      effectiveType: effectiveTypes[rowIndex],
    }));
  }

  // Mark rows within `contextLines` of any changed row as visible.
  const keep = new Array<boolean>(rows.length).fill(false);
  let hasAnyChange = false;
  for (let i = 0; i < rows.length; i++) {
    if (effectiveTypes[i] !== 'equal') {
      hasAnyChange = true;
      const lo = Math.max(0, i - contextLines);
      const hi = Math.min(rows.length - 1, i + contextLines);
      for (let j = lo; j <= hi; j++) {
        keep[j] = true;
      }
    }
  }

  // If the entire file is identical, show the first 12 lines and fold the rest if long.
  if (!hasAnyChange) {
    if (rows.length <= 20) {
      return rows.map((row, rowIndex) => ({
        kind: 'row',
        rowIndex,
        row,
        effectiveType: 'equal',
      }));
    }
    for (let i = 0; i < Math.min(12, rows.length); i++) {
      keep[i] = true;
    }
  }

  const out: CodeDiffDisplayItem[] = [];
  let i = 0;
  while (i < rows.length) {
    if (keep[i]) {
      out.push({
        kind: 'row',
        rowIndex: i,
        row: rows[i],
        effectiveType: effectiveTypes[i],
      });
      i += 1;
      continue;
    }

    const start = i;
    while (i < rows.length && !keep[i]) {
      i += 1;
    }
    const end = i - 1;
    const hiddenCount = end - start + 1;
    const regionId = `fold-${start}-${end}`;

    // Don't fold tiny 1-2 line gaps; showing them directly is cleaner than a fold bar.
    if (hiddenCount <= 2 || expanded.has(regionId)) {
      for (let k = start; k <= end; k++) {
        out.push({
          kind: 'row',
          rowIndex: k,
          row: rows[k],
          effectiveType: effectiveTypes[k],
        });
      }
    } else {
      out.push({
        kind: 'folded',
        id: regionId,
        startIndex: start,
        endIndex: end,
        hiddenCount,
        baselineStart: rows[start]?.baselineLine ?? null,
        targetStart: rows[start]?.targetLine ?? null,
      });
    }
  }

  return out;
}

/**
 * Find starting line indices of contiguous diff hunks for Previous/Next Hunk stepping.
 */
export function collectCodeDiffHunks(
  rows: ReadonlyArray<AlignedLineRow>,
  ignoreWhitespace = false
): Array<{ hunkIndex: number; rowIndex: number; lineNumber: number | null }> {
  const hunks: Array<{ hunkIndex: number; rowIndex: number; lineNumber: number | null }> = [];
  let inHunk = false;
  for (let i = 0; i < rows.length; i++) {
    const eff = resolveEffectiveRowType(rows[i], ignoreWhitespace);
    if (eff !== 'equal') {
      if (!inHunk) {
        hunks.push({
          hunkIndex: hunks.length,
          rowIndex: i,
          lineNumber: rows[i].targetLine ?? rows[i].baselineLine ?? i + 1,
        });
        inHunk = true;
      }
    } else {
      inHunk = false;
    }
  }
  return hunks;
}

/**
 * Generate a standard Git-compatible Unified Diff (.diff) patch from aligned rows.
 */
export function buildUnifiedDiffPatch(
  rows: ReadonlyArray<AlignedLineRow>,
  baselineName = 'baseline',
  targetName = 'target',
  contextLines = 3
): string {
  const header = [`--- a/${baselineName}`, `+++ b/${targetName}`];
  if (rows.length === 0) return header.join('\n') + '\n';

  // Identify changed row ranges expanded by contextLines, then merge overlapping hunks.
  const ranges: Array<[number, number]> = [];
  for (let i = 0; i < rows.length; i++) {
    if (rows[i].type !== 'equal') {
      const start = Math.max(0, i - contextLines);
      const end = Math.min(rows.length - 1, i + contextLines);
      if (ranges.length > 0 && start <= ranges[ranges.length - 1][1] + 1) {
        ranges[ranges.length - 1][1] = Math.max(ranges[ranges.length - 1][1], end);
      } else {
        ranges.push([start, end]);
      }
    }
  }

  if (ranges.length === 0) {
    return `${header.join('\n')}\n# No differences detected\n`;
  }

  const lines: string[] = [...header];
  for (const [start, end] of ranges) {
    const body: string[] = [];
    let oldStart: number | null = null;
    let newStart: number | null = null;
    let oldCount = 0;
    let newCount = 0;

    for (let i = start; i <= end; i++) {
      const r = rows[i];
      if (r.type === 'equal') {
        if (oldStart === null && r.baselineLine != null) oldStart = r.baselineLine;
        if (newStart === null && r.targetLine != null) newStart = r.targetLine;
        body.push(` ${r.baselineText ?? ''}`);
        oldCount += 1;
        newCount += 1;
      } else if (r.type === 'delete') {
        if (oldStart === null && r.baselineLine != null) oldStart = r.baselineLine;
        body.push(`-${r.baselineText ?? ''}`);
        oldCount += 1;
      } else if (r.type === 'insert') {
        if (newStart === null && r.targetLine != null) newStart = r.targetLine;
        body.push(`+${r.targetText ?? ''}`);
        newCount += 1;
      } else {
        if (oldStart === null && r.baselineLine != null) oldStart = r.baselineLine;
        if (newStart === null && r.targetLine != null) newStart = r.targetLine;
        body.push(`-${r.baselineText ?? ''}`);
        body.push(`+${r.targetText ?? ''}`);
        oldCount += 1;
        newCount += 1;
      }
    }

    const os = oldStart ?? 1;
    const ns = newStart ?? 1;
    lines.push(`@@ -${os},${oldCount} +${ns},${newCount} @@`);
    lines.push(...body);
  }

  return lines.join('\n') + '\n';
}

/**
 * Bucket aligned code rows into a proportional vertical minimap heat ruler.
 */
export function buildCodeMinimapSegments(
  rows: ReadonlyArray<AlignedLineRow>,
  maxBuckets = 120,
  ignoreWhitespace = false
): CodeMinimapSegment[] {
  if (rows.length === 0) return [];
  const bucketCount = Math.min(rows.length, Math.max(1, maxBuckets));
  const segments: CodeMinimapSegment[] = [];

  for (let b = 0; b < bucketCount; b++) {
    const start = Math.floor((b * rows.length) / bucketCount);
    const end = Math.max(start + 1, Math.floor(((b + 1) * rows.length) / bucketCount));
    let hasInsert = false;
    let hasDelete = false;
    let hasReplace = false;
    let jumpLine: number | null = null;
    let jumpRowIndex = start;

    for (let i = start; i < end && i < rows.length; i++) {
      const eff = resolveEffectiveRowType(rows[i], ignoreWhitespace);
      if (eff !== 'equal') {
        if (jumpLine === null) {
          jumpLine = rows[i].targetLine ?? rows[i].baselineLine ?? i + 1;
          jumpRowIndex = i;
        }
        if (eff === 'replace') hasReplace = true;
        else if (eff === 'insert') hasInsert = true;
        else if (eff === 'delete') hasDelete = true;
      }
    }

    let type: CodeMinimapSegment['type'] = 'equal';
    if (hasReplace || (hasInsert && hasDelete)) type = 'replace';
    else if (hasInsert) type = 'insert';
    else if (hasDelete) type = 'delete';

    if (jumpLine === null) {
      jumpLine = rows[start]?.targetLine ?? rows[start]?.baselineLine ?? start + 1;
    }

    segments.push({
      bucketIndex: b,
      type,
      jumpLine,
      rowIndex: jumpRowIndex,
    });
  }

  return segments;
}

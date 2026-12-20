import type {
  MarkdownExtensionPayload,
  StructuredExtensionPayload,
} from '../types/unifiedCompare';

export type StructuredTreeNode = NonNullable<StructuredExtensionPayload['treeNodes']>[number];
export type CsvRowDiffPreview = NonNullable<StructuredExtensionPayload['previewRows']>[number];
export type MarkdownStructuralNode = MarkdownExtensionPayload['structuralNodes'][number];

export interface StructuredStatusCounts {
  total: number;
  changed: number;
  added: number;
  removed: number;
  modified: number;
  typeChanged: number;
}

export interface MarkdownSectionSummary {
  sectionPath: string;
  totalBlocks: number;
  changedBlocks: number;
  formatOnlyBlocks: number;
  firstLine: number | null;
  status: 'added' | 'removed' | 'modified' | 'source_only_changed' | 'equal';
}

/**
 * Neutralize spreadsheet formula injection (=, +, -, @, tab, CR) and RFC-4180 quote a CSV cell.
 */
export function escapeSafeCsvCell(value: unknown): string {
  let str = value == null ? '' : String(value);
  if (/^[=+\-@\t\r]/.test(str)) {
    str = `'${str}`;
  }
  if (/[",\r\n]/.test(str)) {
    return `"${str.replace(/"/g, '""')}"`;
  }
  return str;
}

/**
 * Count node statuses for StructuredDataViewer filter pills.
 */
export function countStructuredNodeStatuses(
  nodes: ReadonlyArray<StructuredTreeNode>
): StructuredStatusCounts {
  let added = 0;
  let removed = 0;
  let modified = 0;
  let typeChanged = 0;
  for (const n of nodes) {
    if (n.status === 'added') added += 1;
    else if (n.status === 'removed') removed += 1;
    else if (n.status === 'modified') modified += 1;
    else if (n.status === 'type_changed') typeChanged += 1;
  }
  return {
    total: nodes.length,
    changed: added + removed + modified + typeChanged,
    added,
    removed,
    modified,
    typeChanged,
  };
}

/**
 * Collect CSV columns that actually differ (or were added/removed in schema) so wide tables can hide unchanged columns.
 */
export function resolveChangedCsvColumns(
  columns: ReadonlyArray<string>,
  baselineColumns: ReadonlyArray<string>,
  targetColumns: ReadonlyArray<string>,
  rows: ReadonlyArray<CsvRowDiffPreview>
): string[] {
  const baseSet = new Set(baselineColumns);
  const targSet = new Set(targetColumns);
  const changedSet = new Set<string>();

  for (const col of columns) {
    if (!baseSet.has(col) || !targSet.has(col)) {
      changedSet.add(col);
    }
  }
  for (const row of rows) {
    if (row.status === 'modified') {
      for (const c of row.changedColumns || []) {
        changedSet.add(c);
      }
    }
  }

  const filtered = columns.filter((col) => changedSet.has(col));
  return filtered.length > 0 ? filtered : [...columns];
}

/**
 * Build a formula-safe CSV export string for JSON/YAML/XML tree diffs.
 */
export function buildStructuredTreeDiffCsv(nodes: ReadonlyArray<StructuredTreeNode>): string {
  const header = ['status', 'path', 'baseline_type', 'baseline_value', 'target_type', 'target_value'];
  const lines = [header.map(escapeSafeCsvCell).join(',')];
  for (const n of nodes) {
    lines.push(
      [
        n.status,
        n.path,
        n.baselineType || '',
        n.baselineValue || '',
        n.targetType || '',
        n.targetValue || '',
      ]
        .map(escapeSafeCsvCell)
        .join(',')
    );
  }
  return '\ufeff' + lines.join('\r\n') + '\r\n';
}

/**
 * Build a formula-safe CSV export string for CSV row diffs.
 */
export function buildCsvRowDiffExport(
  columns: ReadonlyArray<string>,
  rows: ReadonlyArray<CsvRowDiffPreview>
): string {
  const header = ['status', 'record_key', 'changed_columns', ...columns];
  const lines = [header.map(escapeSafeCsvCell).join(',')];
  for (const r of rows) {
    const changedCols = (r.changedColumns || []).join(';');
    const cellValues = columns.map((col) => {
      const a = r.baseline?.[col] ?? '';
      const b = r.target?.[col] ?? '';
      if (r.status === 'modified' && (r.changedColumns || []).includes(col)) {
        return `${a} -> ${b}`;
      }
      return r.status === 'removed' ? a : b || a;
    });
    lines.push([r.status, r.recordKey, changedCols, ...cellValues].map(escapeSafeCsvCell).join(','));
  }
  return '\ufeff' + lines.join('\r\n') + '\r\n';
}

/**
 * Group Markdown structural nodes by sectionPath to drive an interactive TOC sidebar.
 */
export function buildMarkdownSectionOutline(
  nodes: ReadonlyArray<MarkdownStructuralNode>
): MarkdownSectionSummary[] {
  const order: string[] = [];
  const map = new Map<string, MarkdownSectionSummary>();

  for (const node of nodes) {
    const key = node.sectionPath?.trim() || '文档根目录';
    let entry = map.get(key);
    if (!entry) {
      entry = {
        sectionPath: key,
        totalBlocks: 0,
        changedBlocks: 0,
        formatOnlyBlocks: 0,
        firstLine: node.targetLine ?? node.baselineLine ?? null,
        status: 'equal',
      };
      map.set(key, entry);
      order.push(key);
    }

    entry.totalBlocks += 1;
    if (entry.firstLine == null) {
      entry.firstLine = node.targetLine ?? node.baselineLine ?? null;
    }

    if (node.status === 'source_only_changed') {
      entry.formatOnlyBlocks += 1;
      if (entry.status === 'equal') entry.status = 'source_only_changed';
    } else if (node.status !== 'equal') {
      entry.changedBlocks += 1;
      if (entry.status === 'equal' || entry.status === 'source_only_changed') {
        entry.status =
          node.status === 'added' || node.status === 'removed' ? node.status : 'modified';
      } else if (entry.status !== node.status) {
        entry.status = 'modified';
      }
    }
  }

  return order.map((k) => map.get(k)!);
}

/**
 * Generate a clean Markdown review digest of changed blocks for PR comments or release notes.
 */
export function buildMarkdownChangeDigest(
  nodes: ReadonlyArray<MarkdownStructuralNode>,
  baselineName = 'baseline.md',
  targetName = 'target.md'
): string {
  const changed = nodes.filter((n) => n.status !== 'equal');
  const lines = [
    `### Markdown 变更摘要（${baselineName} → ${targetName}）`,
    '',
    changed.length === 0
      ? '- 未检测到结构或内容变更。'
      : `共检测到 **${changed.length}** 处结构块变更：`,
  ];

  for (const n of changed.slice(0, 40)) {
    const tag =
      n.status === 'added'
        ? '新增'
        : n.status === 'removed'
          ? '删除'
          : n.status === 'source_only_changed'
            ? '仅格式'
            : n.status === 'moved'
              ? '移动'
              : '修改';
    const loc = `L${n.baselineLine ?? '-'}→L${n.targetLine ?? '-'}`;
    const snippet = (n.targetText || n.baselineText || '').replace(/\s+/g, ' ').slice(0, 80);
    lines.push(`- **[${tag}]** \`${n.sectionPath}\` (${n.nodeType}, ${loc}): ${snippet}`);
  }

  if (changed.length > 40) {
    lines.push(`- … 其余 ${changed.length - 40} 处变更请查看完整报告。`);
  }

  return lines.join('\n') + '\n';
}

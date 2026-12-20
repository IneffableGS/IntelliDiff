import assert from 'node:assert/strict';
import { describe, it } from 'node:test';
import {
  buildCsvRowDiffExport,
  buildMarkdownChangeDigest,
  buildMarkdownSectionOutline,
  buildStructuredTreeDiffCsv,
  countStructuredNodeStatuses,
  escapeSafeCsvCell,
  resolveChangedCsvColumns,
  type CsvRowDiffPreview,
  type MarkdownStructuralNode,
  type StructuredTreeNode,
} from './stage3DiffHelpers';

describe('stage3DiffHelpers', () => {
  it('neutralizes spreadsheet formula prefixes and quotes special CSV cells', () => {
    assert.equal(escapeSafeCsvCell('=SUM(A1:A2)'), "'=SUM(A1:A2)");
    assert.equal(escapeSafeCsvCell('+123'), "'+123");
    assert.equal(escapeSafeCsvCell('a, "b"'), '"a, ""b"""');
    assert.equal(escapeSafeCsvCell('plain'), 'plain');
  });

  it('counts structured node statuses accurately and exports safe CSV', () => {
    const nodes: StructuredTreeNode[] = [
      { path: '$.a', depth: 1, status: 'added', baselineValue: '', targetType: 'string', targetValue: 'hi' },
      { path: '$.b', depth: 1, status: 'removed', baselineType: 'number', baselineValue: '1', targetValue: '' },
      {
        path: '$.c',
        depth: 1,
        status: 'type_changed',
        baselineType: 'number',
        baselineValue: '100',
        targetType: 'string',
        targetValue: '=100',
      },
      { path: '$.d', depth: 1, status: 'equal', baselineValue: 'ok', targetValue: 'ok' },
    ];
    const counts = countStructuredNodeStatuses(nodes);
    assert.deepEqual(counts, {
      total: 4,
      changed: 3,
      added: 1,
      removed: 1,
      modified: 0,
      typeChanged: 1,
    });
    const csv = buildStructuredTreeDiffCsv(nodes);
    assert.ok(csv.includes("'=100"));
    assert.ok(csv.includes('type_changed,$.c'));
  });

  it('isolates changed CSV columns and exports row diffs', () => {
    const rows: CsvRowDiffPreview[] = [
      {
        status: 'modified',
        recordKey: '001',
        baselineRow: 2,
        targetRow: 2,
        baseline: { id: '001', name: 'A', price: '10' },
        target: { id: '001', name: 'A', price: '12' },
        changedColumns: ['price'],
      },
    ];
    const cols = resolveChangedCsvColumns(['id', 'name', 'price'], ['id', 'name', 'price'], ['id', 'name', 'price'], rows);
    assert.deepEqual(cols, ['price']);
    const exported = buildCsvRowDiffExport(['id', 'price'], rows);
    assert.ok(exported.includes('10 -> 12'));
  });

  it('groups Markdown nodes into section outline and builds digest', () => {
    const nodes: MarkdownStructuralNode[] = [
      {
        status: 'equal',
        nodeType: 'heading',
        sectionPath: '1. 保障范围',
        baselineLine: 1,
        targetLine: 1,
        baselineText: '1. 保障范围',
        targetText: '1. 保障范围',
      },
      {
        status: 'modified',
        nodeType: 'paragraph',
        sectionPath: '1. 保障范围',
        baselineLine: 3,
        targetLine: 3,
        baselineText: '等待期 90 天',
        targetText: '等待期 180 天',
      },
      {
        status: 'source_only_changed',
        nodeType: 'paragraph',
        sectionPath: '2. 附则',
        baselineLine: 10,
        targetLine: 10,
        baselineText: '*说明*',
        targetText: '_说明_',
      },
    ];
    const outline = buildMarkdownSectionOutline(nodes);
    assert.equal(outline.length, 2);
    assert.equal(outline[0].changedBlocks, 1);
    assert.equal(outline[0].status, 'modified');
    assert.equal(outline[1].formatOnlyBlocks, 1);
    assert.equal(outline[1].status, 'source_only_changed');

    const digest = buildMarkdownChangeDigest(nodes, 'v1.md', 'v2.md');
    assert.ok(digest.includes('v1.md → v2.md'));
    assert.ok(digest.includes('**[修改]**'));
    assert.ok(digest.includes('**[仅格式]**'));
  });
});

import assert from 'node:assert/strict';
import { describe, it } from 'node:test';
import type { AlignedLineRow } from '../types/unifiedCompare';
import {
  buildCodeMinimapSegments,
  buildUnifiedDiffPatch,
  collectCodeDiffHunks,
  foldUnchangedCodeRows,
  resolveEffectiveRowType,
} from './codeDiffHelpers';

function makeEqualRows(count: number, startLine = 1): AlignedLineRow[] {
  return Array.from({ length: count }, (_, idx) => ({
    type: 'equal',
    baselineLine: startLine + idx,
    targetLine: startLine + idx,
    baselineText: `line ${startLine + idx}`,
    targetText: `line ${startLine + idx}`,
  }));
}

describe('codeDiffHelpers', () => {
  it('folds long unchanged runs while preserving context lines around changes', () => {
    const rows: AlignedLineRow[] = [
      ...makeEqualRows(10, 1),
      {
        type: 'replace',
        baselineLine: 11,
        targetLine: 11,
        baselineText: 'const x = 1;',
        targetText: 'const x = 2;',
      },
      ...makeEqualRows(10, 12),
    ];

    const items = foldUnchangedCodeRows(rows, { enabled: true, contextLines: 2 });
    const folded = items.filter((item) => item.kind === 'folded');
    assert.equal(folded.length, 2);
    assert.equal(folded[0].kind === 'folded' && folded[0].hiddenCount, 8);
    assert.equal(folded[1].kind === 'folded' && folded[1].hiddenCount, 8);

    // Expanding first region reveals its hidden lines
    const firstId = folded[0].kind === 'folded' ? folded[0].id : '';
    const expandedItems = foldUnchangedCodeRows(rows, {
      enabled: true,
      contextLines: 2,
      expandedRegionIds: new Set([firstId]),
    });
    assert.equal(expandedItems.filter((item) => item.kind === 'folded').length, 1);
  });

  it('treats whitespace-only replace rows as equal when ignoreWhitespace is enabled', () => {
    const row: AlignedLineRow = {
      type: 'replace',
      baselineLine: 1,
      targetLine: 1,
      baselineText: 'const a = 1;',
      targetText: 'const   a   =   1;',
    };
    assert.equal(resolveEffectiveRowType(row, false), 'replace');
    assert.equal(resolveEffectiveRowType(row, true), 'equal');
  });

  it('generates valid unified diff patch headers and hunks', () => {
    const rows: AlignedLineRow[] = [
      { type: 'equal', baselineLine: 1, targetLine: 1, baselineText: 'import os', targetText: 'import os' },
      { type: 'replace', baselineLine: 2, targetLine: 2, baselineText: 'x = 1', targetText: 'x = 2' },
      { type: 'insert', baselineLine: null, targetLine: 3, baselineText: '', targetText: 'y = 3' },
    ];
    const patch = buildUnifiedDiffPatch(rows, 'old.py', 'new.py', 1);
    assert.ok(patch.includes('--- a/old.py'));
    assert.ok(patch.includes('+++ b/new.py'));
    assert.ok(patch.includes('@@ -1,2 +1,3 @@'));
    assert.ok(patch.includes('-x = 1'));
    assert.ok(patch.includes('+x = 2'));
    assert.ok(patch.includes('+y = 3'));
  });

  it('collects contiguous diff hunks and builds minimap segments', () => {
    const rows: AlignedLineRow[] = [
      ...makeEqualRows(3, 1),
      { type: 'insert', baselineLine: null, targetLine: 4, baselineText: '', targetText: 'added' },
      { type: 'insert', baselineLine: null, targetLine: 5, baselineText: '', targetText: 'added 2' },
      ...makeEqualRows(3, 6),
      { type: 'delete', baselineLine: 9, targetLine: null, baselineText: 'removed', targetText: '' },
    ];
    const hunks = collectCodeDiffHunks(rows);
    assert.equal(hunks.length, 2);
    assert.equal(hunks[0].lineNumber, 4);
    assert.equal(hunks[1].lineNumber, 9);

    const segments = buildCodeMinimapSegments(rows, 9);
    assert.equal(segments.length, 9);
    assert.equal(segments[3].type, 'insert');
    assert.equal(segments[8].type, 'delete');
  });
});

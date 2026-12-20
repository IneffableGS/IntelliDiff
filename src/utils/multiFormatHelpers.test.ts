import assert from 'node:assert/strict';
import { describe, it } from 'node:test';
import type { UnifiedComparisonResult, UnifiedDifference } from '../types/unifiedCompare';
import {
  buildUnifiedJsonScopePayload,
  findMatchingDiffForBbox,
  findMatchingDiffForLine,
  formatDurationMs,
  formatFileSize,
  getVerdictStyleTokens,
  resolveCsvFocusPage,
  tokenizeCodeLine,
  translateChangeType,
  translateDiffCategory,
  validateCompareFile,
} from './multiFormatHelpers';

describe('multiFormatHelpers', () => {
  it('formats file sizes and durations cleanly', () => {
    assert.equal(formatFileSize(512), '512 B');
    assert.equal(formatFileSize(2048), '2.0 KB');
    assert.equal(formatFileSize(3 * 1024 * 1024), '3.00 MB');

    assert.equal(formatDurationMs(420), '420ms');
    assert.equal(formatDurationMs(2350), '2.4s');
    assert.equal(formatDurationMs(125000), '2m 5s');
    assert.equal(formatDurationMs(null), '—');
  });

  it('validates per-format upload file size limits', () => {
    assert.equal(validateCompareFile({ name: 'a.py', size: 1024 }, 'code'), null);
    assert.ok(validateCompareFile({ name: 'huge.py', size: 25 * 1024 * 1024 }, 'code')?.includes('超出当前格式上限'));
    assert.equal(validateCompareFile({ name: 'photo.png', size: 30 * 1024 * 1024 }, 'image'), null);
    assert.ok(validateCompareFile({ name: 'huge.png', size: 45 * 1024 * 1024 }, 'image')?.includes('超出当前格式上限'));
  });

  it('translates diff categories and change types to Chinese', () => {
    assert.equal(translateDiffCategory('code_ast'), 'AST 语义');
    assert.equal(translateDiffCategory('pixel_region'), '局部图像');
    assert.equal(translateChangeType('control_flow_changed'), '控制流变更');
    assert.equal(translateChangeType('type_changed'), '类型变更');
  });

  it('returns DESIGN.md semantic tokens for verdicts', () => {
    assert.equal(getVerdictStyleTokens('PASS').textCls, 'text-success');
    assert.equal(getVerdictStyleTokens('FAIL').textCls, 'text-danger');
    assert.ok(getVerdictStyleTokens('REVIEW_REQUIRED').badgeCls.includes('wb-badge-warning'));
  });

  it('tokenizes code lines with language-aware comments', () => {
    // JS decrement operator `i--` must NOT be treated as a SQL comment
    const jsTokens = tokenizeCodeLine('for (let i = 10; i--; ) { // loop', 'javascript');
    assert.equal(jsTokens.some((t) => t.kind === 'comment' && t.text.startsWith('--')), false);
    assert.equal(jsTokens.some((t) => t.kind === 'comment' && t.text === '// loop'), true);

    // CSS `#id` selector must NOT be treated as a Python comment
    const cssTokens = tokenizeCodeLine('#header { color: red; } /* note */', 'css');
    assert.equal(cssTokens.some((t) => t.kind === 'comment' && t.text.startsWith('#')), false);
    assert.equal(cssTokens.some((t) => t.kind === 'comment' && t.text === '/* note */'), true);

    // Python `#` comment and SQL `--` comment should be recognized
    const pyTokens = tokenizeCodeLine('def calc(x): # compute', 'python');
    assert.equal(pyTokens.some((t) => t.kind === 'keyword' && t.text === 'def'), true);
    assert.equal(pyTokens.some((t) => t.kind === 'comment' && t.text === '# compute'), true);

    const sqlTokens = tokenizeCodeLine('SELECT id FROM t -- query', 'sql');
    assert.equal(sqlTokens.some((t) => t.kind === 'keyword' && t.text === 'SELECT'), true);
    assert.equal(sqlTokens.some((t) => t.kind === 'comment' && t.text === '-- query'), true);
  });

  it('resolves CSV focus page accurately', () => {
    const rows = Array.from({ length: 170 }, (_, i) => ({
      recordKey: `K-${i}`,
      baselineRow: i + 1,
      targetRow: i + 1,
    }));
    assert.deepEqual(resolveCsvFocusPage(rows, 'K-95', null, 80), { rowIndex: 95, page: 1 });
    assert.deepEqual(resolveCsvFocusPage(rows, null, 165, 80), { rowIndex: 164, page: 2 });
    assert.equal(resolveCsvFocusPage(rows, 'MISSING', null, 80), null);
  });

  it('matches diffs by line range and bbox coordinates', () => {
    const diffs = [
      {
        diffId: 'd1',
        location: { side: 'both', locationType: 'line_range', lineStart: 10, lineEnd: 14 },
      },
      {
        diffId: 'd2',
        location: { side: 'both', locationType: 'pixel_rect', bbox: [20, 30, 40, 50] },
      },
    ] as unknown as UnifiedDifference[];

    assert.equal(findMatchingDiffForLine(diffs, 12)?.diffId, 'd1');
    assert.equal(findMatchingDiffForLine(diffs, 99), null);
    assert.equal(findMatchingDiffForBbox(diffs, [20.5, 29.8, 40, 50])?.diffId, 'd2');
    assert.equal(findMatchingDiffForBbox(diffs, [100, 100, 10, 10]), null);
  });

  it('omits base64 image URIs in full JSON scope preview', () => {
    const mockResult = {
      taskId: 't1',
      formatFamily: 'image',
      engineId: 'image_v1',
      engineVersion: '2.0.0',
      verdict: 'FAIL',
      verdictLabel: '不一致',
      statement: '有像素差异',
      coverage: { completeness: 'complete', isComplete: true, uninspectedRegions: [], channels: {}, limitations: [] },
      differences: [],
      extensions: {
        image: {
          formatFamily: 'image',
          schemaVersion: '1.0',
          payload: {
            compareMode: 'visual_content',
            options: {},
            metrics: {
              byteIdentical: false,
              pixelBackend: 'pillow',
              diffPixelRatio: 0.1,
              meanAbsError: 5,
              psnrDb: 30,
              ssim: 0.9,
              dhashDistance: 2,
              diffRegionCount: 1,
            },
            diffRegions: [],
            baselineDataUri: 'data:image/png;base64,AAA',
            targetDataUri: 'data:image/png;base64,BBB',
            heatmapDataUri: 'data:image/png;base64,CCC',
          },
        },
      },
    } as unknown as UnifiedComparisonResult;

    const scoped = buildUnifiedJsonScopePayload(mockResult, 'full') as UnifiedComparisonResult;
    assert.equal(scoped.extensions.image?.payload.baselineDataUri, '[base64-image-omitted]');
    assert.equal(scoped.extensions.image?.payload.targetDataUri, '[base64-image-omitted]');
    assert.equal(scoped.extensions.image?.payload.heatmapDataUri, '[base64-image-omitted]');
  });
});

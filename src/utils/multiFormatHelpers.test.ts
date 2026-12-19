import { describe, expect, it } from 'vitest';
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
    expect(formatFileSize(512)).toBe('512 B');
    expect(formatFileSize(2048)).toBe('2.0 KB');
    expect(formatFileSize(3 * 1024 * 1024)).toBe('3.00 MB');

    expect(formatDurationMs(420)).toBe('420ms');
    expect(formatDurationMs(2350)).toBe('2.4s');
    expect(formatDurationMs(125000)).toBe('2m 5s');
    expect(formatDurationMs(null)).toBe('—');
  });

  it('validates per-format upload file size limits', () => {
    expect(validateCompareFile({ name: 'a.py', size: 1024 }, 'code')).toBeNull();
    expect(validateCompareFile({ name: 'huge.py', size: 25 * 1024 * 1024 }, 'code')).toContain('超出当前格式上限');
    expect(validateCompareFile({ name: 'photo.png', size: 30 * 1024 * 1024 }, 'image')).toBeNull();
    expect(validateCompareFile({ name: 'huge.png', size: 45 * 1024 * 1024 }, 'image')).toContain('超出当前格式上限');
  });

  it('translates diff categories and change types to Chinese', () => {
    expect(translateDiffCategory('code_ast')).toBe('AST 语义');
    expect(translateDiffCategory('pixel_region')).toBe('局部图像');
    expect(translateChangeType('control_flow_changed')).toBe('控制流变更');
    expect(translateChangeType('type_changed')).toBe('类型变更');
  });

  it('returns DESIGN.md semantic tokens for verdicts', () => {
    expect(getVerdictStyleTokens('PASS').textCls).toBe('text-success');
    expect(getVerdictStyleTokens('FAIL').textCls).toBe('text-danger');
    expect(getVerdictStyleTokens('REVIEW_REQUIRED').badgeCls).toContain('wb-badge-warning');
  });

  it('tokenizes code lines with language-aware comments', () => {
    // JS decrement operator `i--` must NOT be treated as a SQL comment
    const jsTokens = tokenizeCodeLine('for (let i = 10; i--; ) { // loop', 'javascript');
    expect(jsTokens.some((t) => t.kind === 'comment' && t.text.startsWith('--'))).toBe(false);
    expect(jsTokens.some((t) => t.kind === 'comment' && t.text === '// loop')).toBe(true);

    // CSS `#id` selector must NOT be treated as a Python comment
    const cssTokens = tokenizeCodeLine('#header { color: red; } /* note */', 'css');
    expect(cssTokens.some((t) => t.kind === 'comment' && t.text.startsWith('#'))).toBe(false);
    expect(cssTokens.some((t) => t.kind === 'comment' && t.text === '/* note */')).toBe(true);

    // Python `#` comment and SQL `--` comment should be recognized
    const pyTokens = tokenizeCodeLine('def calc(x): # compute', 'python');
    expect(pyTokens.some((t) => t.kind === 'keyword' && t.text === 'def')).toBe(true);
    expect(pyTokens.some((t) => t.kind === 'comment' && t.text === '# compute')).toBe(true);

    const sqlTokens = tokenizeCodeLine('SELECT id FROM t -- query', 'sql');
    expect(sqlTokens.some((t) => t.kind === 'keyword' && t.text === 'SELECT')).toBe(true);
    expect(sqlTokens.some((t) => t.kind === 'comment' && t.text === '-- query')).toBe(true);
  });

  it('resolves CSV focus page accurately', () => {
    const rows = Array.from({ length: 170 }, (_, i) => ({
      recordKey: `K-${i}`,
      baselineRow: i + 1,
      targetRow: i + 1,
    }));
    expect(resolveCsvFocusPage(rows, 'K-95', null, 80)).toEqual({ rowIndex: 95, page: 1 });
    expect(resolveCsvFocusPage(rows, null, 165, 80)).toEqual({ rowIndex: 164, page: 2 });
    expect(resolveCsvFocusPage(rows, 'MISSING', null, 80)).toBeNull();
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

    expect(findMatchingDiffForLine(diffs, 12)?.diffId).toBe('d1');
    expect(findMatchingDiffForLine(diffs, 99)).toBeNull();
    expect(findMatchingDiffForBbox(diffs, [20.5, 29.8, 40, 50])?.diffId).toBe('d2');
    expect(findMatchingDiffForBbox(diffs, [100, 100, 10, 10])).toBeNull();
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
    expect(scoped.extensions.image?.payload.baselineDataUri).toBe('[base64-image-omitted]');
    expect(scoped.extensions.image?.payload.targetDataUri).toBe('[base64-image-omitted]');
    expect(scoped.extensions.image?.payload.heatmapDataUri).toBe('[base64-image-omitted]');
  });
});

import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import {
  buildGenericPdfHtmlReport,
  buildPageHeatOverview,
  classifyPageHeat,
  escapeReportHtml,
  isBusinessVerifyMode,
  resolvePdfWorkspaceMode,
} from './pdfWorkspaceHelpers';

describe('pdfWorkspaceHelpers', () => {
  it('resolves workspace mode cleanly by route', () => {
    assert.equal(resolvePdfWorkspaceMode('/'), 'generic-pdf');
    assert.equal(resolvePdfWorkspaceMode('/compare/pdf'), 'generic-pdf');
    assert.equal(resolvePdfWorkspaceMode('/compare/new'), 'generic-pdf');
    assert.equal(resolvePdfWorkspaceMode('/verify/policy'), 'policy-verify');
    assert.equal(resolvePdfWorkspaceMode('/verify/manual'), 'manual-verify');

    assert.equal(isBusinessVerifyMode('generic-pdf'), false);
    assert.equal(isBusinessVerifyMode('policy-verify'), true);
    assert.equal(isBusinessVerifyMode('manual-verify'), true);
  });

  it('classifies page heat levels and aggregates overview accurately', () => {
    assert.equal(classifyPageHeat(0), 'none');
    assert.equal(classifyPageHeat(1), 'low');
    assert.equal(classifyPageHeat(2), 'low');
    assert.equal(classifyPageHeat(3), 'medium');
    assert.equal(classifyPageHeat(6), 'medium');
    assert.equal(classifyPageHeat(7), 'high');

    const overview = buildPageHeatOverview([
      { pageNumber: 1, diffCount: 0, sectionName: '封面' },
      { pageNumber: 2, diffCount: 2, sectionName: '正文' },
      { pageNumber: 3, diffCount: 8, sectionName: '附表' },
    ]);
    assert.equal(overview.totalPages, 3);
    assert.equal(overview.changedPageCount, 2);
    assert.equal(overview.unchangedPageCount, 1);
    assert.equal(overview.totalDiffs, 10);
    assert.equal(overview.items[0].heat, 'none');
    assert.equal(overview.items[1].heat, 'low');
    assert.equal(overview.items[2].heat, 'high');
  });

  it('escapes HTML and generates a complete self-contained generic PDF report', () => {
    assert.equal(escapeReportHtml('<script>alert("x")</script>'), '&lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt;');

    const pageSummary = buildPageHeatOverview([
      { pageNumber: 1, diffCount: 1, sectionName: '条款<1>' },
      { pageNumber: 2, diffCount: 0 },
    ]);
    const html = buildGenericPdfHtmlReport({
      oldFileName: 'contract_v1.pdf',
      newFileName: 'contract_v2.pdf',
      oldPageCount: 2,
      newPageCount: 3,
      verdictLabel: '发现 1 处差异',
      generatedAt: '2026-12-20 11:00:00',
      durationLabel: '2.4s',
      pageSummary,
      diffs: [
        {
          id: 'd-1',
          pageNumber: 1,
          kindLabel: '文本',
          title: '违约金比例',
          oldValue: '5%',
          newValue: '<b>10%</b>',
          detail: '第 1 页第 3 段发生变更',
        },
      ],
    });

    assert.match(html, /PDF 内容对比报告/);
    assert.match(html, /contract_v1\.pdf/);
    assert.match(html, /目标文档多 1 页/);
    assert.match(html, /&lt;b&gt;10%&lt;\/b&gt;/);
    assert.doesNotMatch(html, /<b>10%<\/b>/);
  });
});

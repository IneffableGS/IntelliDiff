import test from 'node:test';
import assert from 'node:assert/strict';
import {
  DEFAULT_PHASE1_CAPABILITIES,
  UNIFIED_PROTOCOL_VERSION,
  UnifiedLocation,
  adaptPdfTaskToUnifiedResult,
  normalizeUnifiedReviewStatus,
} from '../types/unifiedCompare';
import { viewerRegistry } from './viewerRegistry';
import {
  COMPARE_CODE_PATH,
  COMPARE_IMAGE_PATH,
  COMPARE_MARKDOWN_PATH,
  COMPARE_NEW_PATH,
  COMPARE_PDF_PATH,
  COMPARE_STRUCTURED_PATH,
  COMPARE_TEXT_PATH,
  HELP_ABOUT_PATH,
  HELP_GUIDE_PATH,
  TASKS_HISTORY_PATH,
  TASKS_PATH,
  VERIFY_POLICY_PATH,
  isCompareNewPath,
  isPolicyVerifyPath,
  isTasksHistoryPath,
  multiFormatRouteFromPath,
  routeForFormatFamily,
  tabFromPath,
} from '../workbenchRoutes';
import {
  canRoleCreateCompare,
  filterNavItemsByRole,
  hasMinRole,
} from './navPolicy';
import {
  buildPastedFile,
  getTemplatesForFormat,
  supportsDirectPaste,
} from './compareWorkbenchPrefs';
import type { PdfCompareTask } from '../types/pdfCompare';

test('Multi-format routes: /compare/* routes map to visual workspace and correct format mode', () => {
  assert.equal(tabFromPath('/'), 'visual');
  assert.equal(tabFromPath(COMPARE_NEW_PATH), 'visual');
  assert.equal(tabFromPath(COMPARE_PDF_PATH), 'visual');
  assert.equal(tabFromPath(COMPARE_IMAGE_PATH), 'visual');
  assert.equal(tabFromPath(COMPARE_TEXT_PATH), 'visual');
  assert.equal(tabFromPath(COMPARE_MARKDOWN_PATH), 'visual');
  assert.equal(tabFromPath(COMPARE_CODE_PATH), 'visual');
  assert.equal(tabFromPath(COMPARE_STRUCTURED_PATH), 'visual');
  assert.equal(multiFormatRouteFromPath('/'), null);
  assert.equal(multiFormatRouteFromPath(COMPARE_PDF_PATH), null);
  assert.equal(multiFormatRouteFromPath(COMPARE_NEW_PATH), 'auto');
  assert.equal(multiFormatRouteFromPath(COMPARE_IMAGE_PATH), 'image');
  assert.equal(multiFormatRouteFromPath(COMPARE_TEXT_PATH), 'text');
  assert.equal(multiFormatRouteFromPath(COMPARE_MARKDOWN_PATH), 'markdown');
  assert.equal(multiFormatRouteFromPath(COMPARE_CODE_PATH), 'code');
  assert.equal(multiFormatRouteFromPath(COMPARE_STRUCTURED_PATH), 'structured_data');
  assert.equal(isCompareNewPath('/compare/new'), true);
  assert.equal(isCompareNewPath('/'), false);
  assert.equal(tabFromPath('/batch-jobs'), 'batch');
  assert.equal(tabFromPath('/verification-records'), 'reconciliation');
  assert.equal(tabFromPath('/analytics'), 'reconciliation');
  assert.equal(tabFromPath('/contracts'), 'reconciliation');
  assert.equal(tabFromPath(VERIFY_POLICY_PATH), 'visual');
  assert.equal(isPolicyVerifyPath(VERIFY_POLICY_PATH), true);
  assert.equal(tabFromPath(TASKS_PATH), 'tasks');
  assert.equal(tabFromPath(TASKS_HISTORY_PATH), 'tasks');
  assert.equal(isTasksHistoryPath(TASKS_HISTORY_PATH), true);
  assert.equal(tabFromPath(HELP_GUIDE_PATH), 'help_guide');
  assert.equal(tabFromPath(HELP_ABOUT_PATH), 'help_about');
  assert.equal(routeForFormatFamily('structured_data'), COMPARE_STRUCTURED_PATH);
});

test('IA RBAC navigation policy filters items by role cleanly', () => {
  const sample = [
    { id: 'compare-text', group: 'compare' as const, minRole: 'reviewer' as const },
    { id: 'tasks-manage', group: 'tasks' as const, minRole: 'viewer' as const },
    { id: 'settings', group: 'system' as const, minRole: 'admin' as const },
  ];
  assert.deepEqual(
    filterNavItemsByRole(sample, 'viewer').map((i) => i.id),
    ['tasks-manage']
  );
  assert.deepEqual(
    filterNavItemsByRole(sample, 'reviewer').map((i) => i.id),
    ['compare-text', 'tasks-manage']
  );
  assert.deepEqual(
    filterNavItemsByRole(sample, 'admin').map((i) => i.id),
    ['compare-text', 'tasks-manage', 'settings']
  );
  assert.equal(canRoleCreateCompare('viewer'), false);
  assert.equal(canRoleCreateCompare('reviewer'), true);
  assert.equal(canRoleCreateCompare('admin'), true);
  assert.equal(hasMinRole('admin', 'reviewer'), true);
});

test('Direct paste builder & templates cover text, structured data, markdown, and code', () => {
  assert.equal(supportsDirectPaste('text'), true);
  assert.equal(supportsDirectPaste('structured_data'), true);
  assert.equal(supportsDirectPaste('markdown'), true);
  assert.equal(supportsDirectPaste('code'), true);
  assert.equal(supportsDirectPaste('image'), false);
  assert.equal(supportsDirectPaste('pdf'), false);

  const jsonBuilt = buildPastedFile({
    content: '{"a":1}',
    side: 'baseline',
    format: 'structured_data',
    structuredSub: 'json',
    codeLang: 'auto',
  });
  assert.equal(jsonBuilt.resolvedFormat, 'structured_data');
  assert.equal(jsonBuilt.file.name, 'pasted-baseline.json');

  const pyBuilt = buildPastedFile({
    content: 'def f(): return 1',
    side: 'target',
    format: 'code',
    structuredSub: 'json',
    codeLang: 'python',
  });
  assert.equal(pyBuilt.resolvedFormat, 'code');
  assert.equal(pyBuilt.file.name, 'pasted-target.py');

  assert.ok(getTemplatesForFormat('text').length >= 2);
  assert.ok(getTemplatesForFormat('structured_data').length >= 2);
  assert.ok(getTemplatesForFormat('code').length >= 2);
});

test('Phase 2-3 ViewerRegistry: all 6 active format viewers are registered', () => {
  const active = viewerRegistry.listActive();
  assert.equal(active.length, 6);
  const families = active.map((v) => v.formatFamily);
  assert.deepEqual(families, ['pdf', 'image', 'text', 'markdown', 'structured_data', 'code']);
  for (const fmt of families) {
    assert.equal(viewerRegistry.hasActiveViewer(fmt), true);
  }
});

test('Phase 1B unified protocol adapter handles real Engine v3.1 dict bbox, coverageCompleteness, and review statuses', () => {
  const realEngineTask = {
    id: 'PC-REAL-V31-001',
    status: 'completed',
    verdict: '存在异常',
    standardVerdict: 'HAS_DIFFERENCES',
    finalVerdict: 'FAIL',
    engineVersion: 'engine-v3.1-recovery-rc1',
    coverageContractVersion: 'coverage-contract-v3.1',
    statement: '检测到基本保险金额与等待期差异',
    summary: {
      oldPageCount: 4,
      newPageCount: 4,
      matchedPages: 4,
      diffCount: 2,
      highRiskCount: 1,
      reviewCount: 0,
      coverage: { text: 'full', tables: 'full', visual: 'native_roi_fast', notes: [] },
      coverageCompleteness: {
        contractVersion: 'coverage-contract-v3.1',
        passEligible: true,
        blockingUninspectedCount: 0,
        unknownScopeCount: 0,
        byModule: { text: 'inspected', tables: 'inspected', visual: 'inspected' },
        uninspectedRegions: [],
      },
    },
    diffs: [
      {
        id: 'D-REAL-1',
        diffType: 'numeric',
        risk: 'high',
        noiseTier: 'critical',
        confidence: 0.96,
        needsReview: false,
        oldPage: 2,
        newPage: 2,
        oldText: '100,000元',
        newText: '200,000元',
        oldBBoxPdf: { x0: 72.5, y0: 140.0, x1: 210.0, y1: 158.5 },
        newBBoxPdf: { x0: 72.5, y0: 140.0, x1: 214.0, y1: 158.5 },
        fieldKey: 'sumInsured',
        fieldLabel: '基本保险金额',
        method: 'text_diff',
        evidenceIds: ['EV-100'],
        evidence: { reason: '关键保额数值发生变化' },
      },
      {
        id: 'D-REAL-2',
        diffType: 'text',
        risk: 'low',
        noiseTier: 'review',
        confidence: undefined,
        needsReview: true,
        oldPage: 3,
        newPage: 3,
        oldText: '备注A',
        newText: '备注B',
        oldBBoxPdf: null,
        newBBoxPdf: null,
        method: 'layout_diff',
        evidence: { reason: '人工标记为误报的页眉差异' },
      },
    ],
    uninspectedRegions: [],
    limitations: [],
    error: '',
    reviews: {
      'D-REAL-1': { status: 'confirmed', note: '人工复核确认', updatedAt: '2026-12-14T00:00:00Z' },
      'D-REAL-2': { status: 'rejected', note: '确认为扫描噪点误报', updatedAt: '2026-12-14T00:01:00Z' },
    },
  } as unknown as PdfCompareTask;

  const unified = adaptPdfTaskToUnifiedResult(realEngineTask);
  assert.equal(unified.protocolVersion, UNIFIED_PROTOCOL_VERSION);
  assert.equal(unified.verdict, 'FAIL');
  assert.equal(unified.coverage.completeness, 'complete');
  assert.equal(unified.coverage.isComplete, true);
  assert.equal(unified.coverage.totalUnits, 4);
  assert.equal(unified.differences.length, 2);

  const [d1, d2] = unified.differences;
  assert.equal(d1.category, 'numeric');
  assert.equal(d1.severity, 'high');
  assert.equal(d1.title, '基本保险金额');
  assert.equal(d1.description, '关键保额数值发生变化');
  assert.equal(d1.location.locationType, 'pdf_bbox');
  assert.deepEqual(d1.location.bbox, [72.5, 140.0, 210.0, 158.5]);
  assert.deepEqual(d1.location.targetBbox, [72.5, 140.0, 214.0, 158.5]);
  assert.equal(d1.reviewStatus, 'confirmed');

  assert.equal(d2.reviewStatus, 'false_positive');
  assert.equal(d2.confidence.score, null);
  assert.equal(d2.confidence.calibrationStatus, 'unavailable');
  assert.equal(normalizeUnifiedReviewStatus('exempted'), 'exempted');
  assert.equal(normalizeUnifiedReviewStatus('unreviewed'), 'pending');
});

test('Phase 1B unified protocol adapter enforces Fail-Closed on uninspected and unknown coverage', () => {
  const uninspectedTask = {
    id: 'PC-9001',
    status: 'completed',
    verdict: '一致',
    standardVerdict: 'CONSISTENT',
    finalVerdict: 'PASS',
    engineVersion: 'engine-v3.1-recovery-rc1',
    statement: '测试 Fail-Closed',
    diffs: [],
    error: '',
    summary: {
      oldPageCount: 2,
      newPageCount: 2,
      matchedPages: 1,
      coverageCompleteness: {
        contractVersion: 'coverage-contract-v3.1',
        passEligible: false,
        blockingUninspectedCount: 1,
        unknownScopeCount: 0,
        uninspectedRegions: [{ page: 2, reason: 'ocr_failed' }],
      },
      coverage: { notes: [] },
    },
  } as unknown as PdfCompareTask;

  const u1 = adaptPdfTaskToUnifiedResult(uninspectedTask);
  assert.notEqual(u1.verdict, 'PASS');
  assert.equal(u1.verdict, 'INCOMPLETE');
  assert.equal(u1.extensions.pdf?.payload.id, 'PC-9001');

  // Unknown coverage completeness MUST also NOT yield PASS
  const unknownCoverageTask = {
    id: 'PC-9002',
    status: 'completed',
    verdict: '一致',
    standardVerdict: 'CONSISTENT',
    finalVerdict: 'PASS',
    engineVersion: 'engine-v3.1-recovery-rc1',
    statement: '测试未知覆盖率降级',
    diffs: [],
    error: '',
    summary: {
      oldPageCount: 2,
      newPageCount: 2,
      coverage: {},
    },
  } as unknown as PdfCompareTask;

  const u2 = adaptPdfTaskToUnifiedResult(unknownCoverageTask);
  assert.equal(u2.coverage.completeness, 'unknown');
  assert.notEqual(u2.verdict, 'PASS');
  assert.equal(u2.verdict, 'REVIEW_REQUIRED');
  assert.equal(DEFAULT_PHASE1_CAPABILITIES.activeFormats.length, 6);
});

test('UnifiedLocation type contract covers all 8 planned format location schemas', () => {
  const samples: UnifiedLocation[] = [
    { side: 'both', locationType: 'pdf_bbox', page: 1, targetPage: 1, bbox: [0, 0, 100, 20] },
    { side: 'both', locationType: 'line_range', lineStart: 10, lineEnd: 12, columnStart: 1, columnEnd: 24, charStart: 120, charEnd: 144 },
    { side: 'both', locationType: 'pixel_rect', bbox: [10, 10, 200, 200], regionLabel: 'logo' },
    { side: 'both', locationType: 'markdown_node', lineStart: 5, lineEnd: 8, path: 'h2[1]/table[0]', nodeType: 'table_cell' },
    { side: 'both', locationType: 'code_ast_node', lineStart: 30, lineEnd: 40, path: 'fn:calc', nodeType: 'FunctionDef', symbolName: 'calc' },
    { side: 'both', locationType: 'json_path', path: '$.items[0].price' },
    { side: 'both', locationType: 'xml_xpath', path: '/ns:Root/ns:Item', namespaceUri: 'urn:test:v1' },
    { side: 'both', locationType: 'csv_cell', rowIndex: 4, columnName: 'amount', recordKey: 'REC-004' },
  ];
  assert.equal(samples.length, 8);
  assert.equal(new Set(samples.map((s) => s.locationType)).size, 8);
});

import test from 'node:test';
import assert from 'node:assert/strict';
import {
  COVERAGE_STATUS_LABEL,
  DOCUMENT_TYPE_LABELS,
  filterSidebarEngineDiffs,
  formatDiffTypeLabel,
  formatPageMappingDiagnostic,
  formatReadableDiffText,
  hasReflowOrMultiPageMatches,
  isInformationalDiff,
  isOversizedOrWholePageHighlight,
  LLM_ASSIST_STATUS_LABEL,
  mapEngineCoreChecksToThreeWay,
  recordGroupKey,
  resolveArchiveIdentityPayload,
  resolveCompareVerdictDisplay,
  resolveHeatmapPair,
  shouldHideEmptyUnanchoredDiff,
  shouldHideSameContentNonSubstantiveDiff,
  shouldHideSidebarDiffForDocumentType,
  shouldIncludeLocalComparisonDiffs,
  shouldShowSidebarDiffPanel,
  summarizePageMappingBadge,
} from './pdfCompareHelpers.ts';
import type { PdfCompareTask } from '../types/pdfCompare.ts';

function makeMinimalTask(overrides: Partial<PdfCompareTask> = {}): PdfCompareTask {
  return {
    id: 'PC-TEST-1',
    status: 'succeeded',
    verdict: '一致',
    statement: '一致',
    createdAt: '2026-12-03T00:00:00Z',
    finishedAt: '2026-12-03T00:00:01Z',
    oldFile: { name: 'old.pdf', size: 100, sha256: 'a', pageCount: 2, pdfVersion: '1.7' },
    newFile: { name: 'new.pdf', size: 100, sha256: 'b', pageCount: 2, pdfVersion: '1.7' },
    summary: {
      oldPageCount: 2,
      newPageCount: 2,
      matchedPages: 2,
      addedPages: 0,
      missingPages: 0,
      splitMergeCandidates: 0,
      diffCount: 0,
      highRiskCount: 0,
      reviewCount: 0,
      coverage: {
        text: 'verified',
        tables: 'verified',
        vectors: 'verified',
        images: 'verified',
        visual: 'verified',
        ocr: 'verified',
        qr: 'verified',
        objects: 'verified',
        notes: [],
      },
    },
    pageMatches: [
      {
        relation: 'one_to_one',
        oldPages: [1],
        newPages: [1],
        oldPage: 1,
        newPage: 1,
        score: 0.99,
        confident: true,
        needsReview: false,
        reason: 'exact',
      },
    ],
    diffs: [],
    limitations: [],
    error: '',
    reviews: {},
    ...overrides,
  };
}

test('V-10: resolveHeatmapPair strictly requires exact oldPage + shownRightPage match', () => {
  const visualPages = [
    { oldPage: 1, newPage: 1, heatmapAfter: '/h1.png' },
  ];
  assert.equal(resolveHeatmapPair(visualPages, 1, 1)?.heatmapAfter, '/h1.png');
  assert.equal(resolveHeatmapPair(visualPages, 1, 2), null);
  assert.equal(resolveHeatmapPair(visualPages, 3, 2), null);
  assert.equal(resolveHeatmapPair([], 1, 1), null);
});

test('V-13: shouldIncludeLocalComparisonDiffs is false when authoritative backend succeeded', () => {
  const task = makeMinimalTask();
  assert.equal(shouldIncludeLocalComparisonDiffs('succeeded', task), false);
  assert.equal(shouldIncludeLocalComparisonDiffs('running', null), true);
  assert.equal(shouldIncludeLocalComparisonDiffs('failed', null), true);
});

test('pdf_object label, informational pill, canonical coverage & LLM status helpers', () => {
  assert.equal(formatDiffTypeLabel('pdf_object'), 'PDF 对象差异');
  assert.equal(DOCUMENT_TYPE_LABELS.product_manual, '产品说明书');
  assert.equal(COVERAGE_STATUS_LABEL.partially_verified, '部分核验');
  assert.equal(COVERAGE_STATUS_LABEL.skipped_by_mode, '按模式跳过');
  assert.equal(COVERAGE_STATUS_LABEL.degraded, '已降级');
  assert.equal(LLM_ASSIST_STATUS_LABEL.degraded_unconfigured, '未配置大模型（已平滑降级）');
  assert.equal(LLM_ASSIST_STATUS_LABEL.skipped_no_complex_diffs, '无复杂差异已跳过');
  assert.equal(isInformationalDiff({ risk: 'low', evidence: { informational: true } }), true);
  assert.equal(isInformationalDiff({ risk: 'high', evidence: { informational: true } }), false);
});

test('hasReflowOrMultiPageMatches detects reflow windows or non-1:1 matches', () => {
  assert.equal(hasReflowOrMultiPageMatches(makeMinimalTask()), false);
  const withReflow = makeMinimalTask({
    summary: {
      ...makeMinimalTask().summary,
      globalReflow: { windowCount: 1, windows: [] },
    },
  });
  assert.equal(hasReflowOrMultiPageMatches(withReflow), true);
});

test('resolveArchiveIdentityPayload supports product manuals without leaking fallbackPolicyNo', () => {
  const manualTask = makeMinimalTask({
    documentType: 'product_manual',
    documentIdentity: {
      documentType: 'product_manual',
      documentKey: 'RZ:111107:瑞众一号版',
      policyNo: null,
    },
  });
  assert.deepEqual(
    resolveArchiveIdentityPayload({
      engineTask: manualTask,
      fallbackPolicyNo: '9999111122223333',
    }),
    {
      documentType: 'product_manual',
      documentKey: 'RZ:111107:瑞众一号版',
      policyNo: '',
    },
  );
});

test('mapEngineCoreChecksToThreeWay & recordGroupKey map non-policy checks and ledger keys cleanly', () => {
  const manualTask = makeMinimalTask({
    documentType: 'product_manual',
    coreChecks: [
      {
        fieldKey: 'InsurerName',
        fieldLabel: '公司主体名称',
        oldPdfValue: '华夏人寿保险股份有限公司',
        newPdfValue: '瑞众人寿保险有限责任公司',
        oldPage: 1,
        newPage: 1,
        status: 'NEW_PLATFORM_ERR',
        note: '不一致',
      },
    ],
  });
  const mapped = mapEngineCoreChecksToThreeWay(manualTask);
  assert.equal(mapped.length, 1);
  assert.equal(mapped[0].id, 'engine-check:InsurerName');
  assert.equal(mapped[0].status, 'NEW_PLATFORM_ERR');
  assert.equal(
    recordGroupKey({
      id: 'VR-1',
      documentType: 'product_manual',
      documentKey: 'RZ:111107:瑞众一号版',
      policyNo: '',
    }),
    'product_manual::RZ:111107:瑞众一号版',
  );
});

test('isOversizedOrWholePageHighlight protects >50% boxes and whole-page technical diffs while keeping localized highlights', () => {
  assert.equal(isOversizedOrWholePageHighlight({ w: 98, h: 98 }), true);
  assert.equal(isOversizedOrWholePageHighlight({ w: 72, h: 72 }), true);
  assert.equal(isOversizedOrWholePageHighlight({ w: 12, h: 4 }), false);
  assert.equal(
    isOversizedOrWholePageHighlight({ w: 10, h: 5 }, { diffType: 'layout', evidence: { kind: 'global_margin_shift' } }),
    true,
  );
  assert.equal(
    isOversizedOrWholePageHighlight({ w: 10, h: 5 }, { diffType: 'technical', evidence: { kind: 'font' } }),
    true,
  );
  assert.equal(
    isOversizedOrWholePageHighlight({ w: 15, h: 8 }, { diffType: 'graphic', evidence: { kind: 'visual_content' } }),
    false,
  );
});

test('formatReadableDiffText replaces raw SHA256 hex prefixes with readable Chinese descriptions', () => {
  const imgDiff = {
    diffType: 'graphic' as const,
    oldText: '1e617c9eae29',
    newText: '6b696b677b57',
    oldBBox: { x: 10, y: 12, w: 18, h: 10 },
    newBBox: { x: 10, y: 12, w: 18, h: 10 },
    evidence: { kind: 'image_content' },
  };
  const oldLabel = formatReadableDiffText(imgDiff, 'old');
  const newLabel = formatReadableDiffText(imgDiff, 'new');
  assert.ok(!oldLabel.includes('1e617c9eae29'));
  assert.ok(!newLabel.includes('6b696b677b57'));
  assert.ok(oldLabel.includes('局部图像内容存在差异'));
  assert.ok(newLabel.includes('候选版'));

  const textDiff = {
    diffType: 'numeric' as const,
    oldText: '保额 10000 元',
    newText: '保额 10001 元',
    oldBBox: { x: 20, y: 40, w: 20, h: 4 },
    newBBox: { x: 20, y: 40, w: 20, h: 4 },
    evidence: { kind: 'replace' },
  };
  assert.equal(formatReadableDiffText(textDiff, 'old'), '保额 10000 元');
  assert.equal(formatReadableDiffText(textDiff, 'new'), '保额 10001 元');
});

test('sidebar diff cards stay gated until comparison and AI base verification settle', () => {
  const task = makeMinimalTask();
  assert.equal(shouldShowSidebarDiffPanel('idle', null), false);
  assert.equal(shouldShowSidebarDiffPanel('running', null), false);
  assert.equal(shouldShowSidebarDiffPanel('running', task), false);
  assert.equal(shouldShowSidebarDiffPanel('failed', null), false);
  assert.equal(shouldShowSidebarDiffPanel('succeeded', null), false);
  assert.equal(
    shouldShowSidebarDiffPanel('succeeded', makeMinimalTask({ llmAssist: { enabled: true, status: 'pending' } })),
    false,
  );
  assert.equal(
    shouldShowSidebarDiffPanel('succeeded', makeMinimalTask({ llmAssist: { enabled: true, status: 'running' } })),
    false,
  );
  assert.equal(
    shouldShowSidebarDiffPanel('succeeded', makeMinimalTask({ llmAssist: { enabled: true, status: 'completed' } })),
    true,
  );
  assert.equal(
    shouldShowSidebarDiffPanel('succeeded', makeMinimalTask({ llmAssist: { enabled: true, status: 'degraded_unconfigured' } })),
    true,
  );
  assert.equal(shouldShowSidebarDiffPanel('succeeded', task), true);
});

test('empty unanchored ghost diffs are filtered and legacy structural page-match diffs format cleanly', () => {
  const ghost = {
    diffType: 'page_structure' as const,
    oldText: '',
    newText: '',
    oldBBox: null,
    newBBox: null,
    evidence: { kind: 'unknown_marker' },
  };
  assert.equal(shouldHideEmptyUnanchoredDiff(ghost, '', ''), true);

  const reflowCoveredSplit = {
    diffType: 'page_structure' as const,
    oldPage: 1,
    newPage: 1,
    oldText: '第 1 页（跨页拆分源页）',
    newText: '第 1–2 页（跨页拆分对应页）',
    oldBBox: null,
    newBBox: null,
    evidence: { kind: 'split_candidate', oldPages: [1], newPages: [1, 2], reflowCovered: true },
  };
  assert.equal(
    shouldHideEmptyUnanchoredDiff(reflowCoveredSplit, reflowCoveredSplit.oldText, reflowCoveredSplit.newText),
    true,
  );

  const legacySplit = {
    diffType: 'page_structure' as const,
    oldPage: 1,
    newPage: 1,
    oldText: '',
    newText: '',
    oldBBox: null,
    newBBox: null,
    evidence: { kind: 'split_candidate', oldPages: [1], newPages: [1, 2] },
  };
  assert.equal(formatReadableDiffText(legacySplit, 'old'), '第 1 页（跨页拆分源页）');
  assert.equal(formatReadableDiffText(legacySplit, 'new'), '第 1–2 页（跨页拆分对应页）');
  assert.equal(
    shouldHideEmptyUnanchoredDiff(
      legacySplit,
      formatReadableDiffText(legacySplit, 'old'),
      formatReadableDiffText(legacySplit, 'new'),
    ),
    false,
  );

  const legacyReordered = {
    diffType: 'page_structure' as const,
    oldText: '',
    newText: '',
    oldBBox: null,
    newBBox: null,
    evidence: {
      kind: 'reordered',
      mapping: [
        { oldPage: 1, newPage: 2 },
        { oldPage: 2, newPage: 1 },
      ],
    },
  };
  assert.equal(formatReadableDiffText(legacyReordered, 'old'), '基准页序：P.1 → P.2');
  assert.equal(formatReadableDiffText(legacyReordered, 'new'), '候选页序：P.2 → P.1');
});

test('product_manual hides PDF metadata and page_geometry diffs in sidebar while preserving policy_contract', () => {
  const metadataDiff = {
    diffType: 'pdf_object' as const,
    method: 'pymupdf-object-metadata',
    oldText: 'creator=Word',
    newText: 'creator=WPS',
    evidence: { kind: 'metadata' },
  };
  const geometryDiff = {
    diffType: 'page_structure' as const,
    method: 'pymupdf-object-geometry',
    oldText: '595.0x842.0',
    newText: '612.0x792.0',
    evidence: { kind: 'page_geometry', boxChanges: { mediabox: {} } },
  };
  const missingPageDiff = {
    diffType: 'page_structure' as const,
    method: 'pymupdf-page-match',
    oldText: '第 3 页条款正文',
    newText: '',
    evidence: { kind: 'missing' },
  };

  assert.equal(shouldHideSidebarDiffForDocumentType(metadataDiff, 'product_manual'), true);
  assert.equal(shouldHideSidebarDiffForDocumentType(geometryDiff, 'product_manual'), true);
  assert.equal(shouldHideSidebarDiffForDocumentType(missingPageDiff, 'product_manual'), false);

  assert.equal(shouldHideSidebarDiffForDocumentType(metadataDiff, 'policy_contract'), false);
  assert.equal(shouldHideSidebarDiffForDocumentType(geometryDiff, 'policy_contract'), false);
});

test('resolveCompareVerdictDisplay reports PDF consistency states without release-blocking jargon', () => {
  assert.equal(
    resolveCompareVerdictDisplay({
      hasUploadedPdf: true,
      isDualReady: true,
      enginePhase: 'running',
      blockerTotal: 2,
      headlineDiffCount: 5,
    }).label,
    '比对中…',
  );
  const inconsistent = resolveCompareVerdictDisplay({
    hasUploadedPdf: true,
    isDualReady: true,
    enginePhase: 'succeeded',
    taskVerdict: '存在异常',
    blockerTotal: 3,
    headlineDiffCount: 4,
  });
  assert.equal(inconsistent.label, '不一致');
  assert.ok(!inconsistent.label.includes('严禁上线'));
  assert.ok(!inconsistent.label.includes('致命'));

  // Strict ADR-03 precedence: FAIL > INCOMPLETE, and missing taskVerdict fails closed to 无法判定
  const failBeatsIncomplete = resolveCompareVerdictDisplay({
    hasUploadedPdf: true,
    isDualReady: true,
    enginePhase: 'succeeded',
    taskVerdict: '无法判定',
    finalVerdict: 'FAIL',
    blockerTotal: 1,
    headlineDiffCount: 1,
  });
  assert.equal(failBeatsIncomplete.label, '不一致');

  const unknownFailsClosed = resolveCompareVerdictDisplay({
    hasUploadedPdf: true,
    isDualReady: true,
    enginePhase: 'succeeded',
    taskVerdict: null,
    blockerTotal: 0,
    headlineDiffCount: 0,
  });
  assert.equal(unknownFailsClosed.label, '无法判定');

  assert.equal(
    resolveCompareVerdictDisplay({
      hasUploadedPdf: true,
      isDualReady: true,
      enginePhase: 'succeeded',
      taskVerdict: '一致',
      blockerTotal: 0,
      headlineDiffCount: 0,
    }).label,
    '一致',
  );
  assert.equal(
    resolveCompareVerdictDisplay({
      hasUploadedPdf: true,
      isDualReady: true,
      enginePhase: 'succeeded',
      taskVerdict: '需复核',
      blockerTotal: 0,
      headlineDiffCount: 0,
    }).label,
    '需复核',
  );
  assert.equal(
    resolveCompareVerdictDisplay({
      hasUploadedPdf: true,
      isDualReady: true,
      enginePhase: 'succeeded',
      taskVerdict: '无法判定',
      blockerTotal: 0,
      headlineDiffCount: 0,
    }).label,
    '无法判定',
  );
});

test('sidebar filters identical-content layout/style noise while preserving defects and distinct real diffs', () => {
  const sameTextPos = {
    diffType: 'layout' as const,
    risk: 'low' as const,
    method: 'pymupdf-text-block',
    oldPage: 4,
    newPage: 4,
    oldText: '保险单',
    newText: '保险单',
    oldBBox: { x: 20, y: 30, w: 8, h: 3 },
    newBBox: { x: 20, y: 35, w: 8, h: 3 },
    evidence: { kind: 'position', informational: true, riskReason: 'margin_sidebar_chrome' },
  };
  const spaceOnlyPos = {
    diffType: 'layout' as const,
    risk: 'low' as const,
    method: 'pymupdf-text-block',
    oldPage: 4,
    newPage: 4,
    oldText: '2 页',
    newText: '2页',
    oldBBox: { x: 35, y: 30, w: 5, h: 3 },
    newBBox: { x: 35, y: 35, w: 5, h: 3 },
    evidence: { kind: 'position', dx: 0, dy: 14 },
  };
  const benignFont = {
    diffType: 'technical' as const,
    risk: 'low' as const,
    method: 'pymupdf-text-block',
    oldPage: 4,
    newPage: 4,
    oldText: '现金价值表',
    newText: '现金价值表',
    oldBBox: { x: 20, y: 40, w: 12, h: 3 },
    newBBox: { x: 20, y: 40, w: 12, h: 3 },
    evidence: { kind: 'font', styleDegradation: 'benign_font_family_mapping' },
  };
  const redEmphasisLost = {
    diffType: 'technical' as const,
    risk: 'medium' as const,
    method: 'pymupdf-text-block',
    oldPage: 4,
    newPage: 4,
    oldText: '责任免除条款',
    newText: '责任免除条款',
    oldBBox: { x: 20, y: 50, w: 20, h: 3 },
    newBBox: { x: 20, y: 50, w: 20, h: 3 },
    evidence: { kind: 'color', styleDegradation: 'emphasis_color_lost' },
  };
  const overlapDefect = {
    diffType: 'layout' as const,
    risk: 'high' as const,
    method: 'layout-health',
    oldPage: 4,
    newPage: 4,
    oldText: '保险单',
    newText: '保险单',
    oldBBox: { x: 20, y: 30, w: 8, h: 3 },
    newBBox: { x: 20, y: 30, w: 8, h: 3 },
    evidence: { kind: 'text_overlap_accident' },
  };
  const realDiff1 = {
    diffType: 'text' as const,
    risk: 'medium' as const,
    method: 'pymupdf-text-block',
    oldPage: 4,
    newPage: 4,
    oldText: '电子投保单',
    newText: '投保单',
    oldBBox: { x: 20, y: 60, w: 12, h: 3 },
    newBBox: { x: 20, y: 60, w: 10, h: 3 },
    evidence: { kind: 'replace' },
  };
  const realDiff1CoLocatedDup = {
    ...realDiff1,
    risk: 'high' as const,
  };
  const realDiff2Elsewhere = {
    ...realDiff1,
    oldBBox: { x: 20, y: 82, w: 12, h: 3 },
    newBBox: { x: 20, y: 82, w: 10, h: 3 },
  };

  assert.equal(shouldHideSameContentNonSubstantiveDiff(sameTextPos, '保险单', '保险单'), true);
  assert.equal(shouldHideSameContentNonSubstantiveDiff(spaceOnlyPos, '2 页', '2页'), true);
  assert.equal(shouldHideSameContentNonSubstantiveDiff(benignFont, '现金价值表', '现金价值表'), true);
  assert.equal(shouldHideSameContentNonSubstantiveDiff(redEmphasisLost, '责任免除条款', '责任免除条款'), false);
  assert.equal(shouldHideSameContentNonSubstantiveDiff(overlapDefect, '保险单', '保险单'), false);

  const filtered = filterSidebarEngineDiffs([
    sameTextPos,
    spaceOnlyPos,
    benignFont,
    redEmphasisLost,
    overlapDefect,
    realDiff1,
    realDiff1CoLocatedDup,
    realDiff2Elsewhere,
  ]);
  // Font/color/style format diffs (including redEmphasisLost) are excluded by the 2026-12-21 compare policy,
  // while overlap defects and distinct substantive content diffs remain preserved.
  assert.equal(filtered.length, 3);
  assert.equal(filtered[0], overlapDefect);
  assert.equal(filtered[1].risk, 'high'); // higher-risk co-located duplicate wins
  assert.equal(filtered[2], realDiff2Elsewhere); // distinct location preserved
});

test('shouldHideEmptyUnanchoredDiff hides reflow-verified uncertain markers but preserves unverified uncertain markers', () => {
  const reflowVerifiedUncertain = {
    oldBBox: null,
    newBBox: null,
    evidence: { kind: 'uncertain', oldPages: [15], newPages: [13], reflowCovered: true, reflowVerified: true },
  };
  const unverifiedUncertain = {
    oldBBox: null,
    newBBox: null,
    evidence: { kind: 'uncertain', oldPages: [15], newPages: [13], reflowCovered: false, reflowVerified: false },
  };
  assert.equal(
    shouldHideEmptyUnanchoredDiff(
      reflowVerifiedUncertain,
      '第 15 页（页码映射置信度不足，需人工复核）',
      '第 13 页（页码映射置信度不足，需人工复核）',
    ),
    true,
  );
  assert.equal(
    shouldHideEmptyUnanchoredDiff(
      unverifiedUncertain,
      '第 15 页（页码映射置信度不足，需人工复核）',
      '第 13 页（页码映射置信度不足，需人工复核）',
    ),
    false,
  );
});

test('filterSidebarEngineDiffs hides layout/font shifts in tolerant mode but preserves all of them in strict mode', () => {
  const mixed = [
    {
      diffType: 'layout' as const,
      risk: 'medium' as const,
      method: 'pymupdf-text-block',
      oldPage: 1,
      newPage: 1,
      oldText: '保险期间：20年',
      newText: '保险期间：20年',
      oldBBox: { x: 10, y: 20, w: 20, h: 4 },
      newBBox: { x: 14, y: 20, w: 20, h: 4 },
      evidence: { kind: 'position', dx: 4.0, dy: 0.0, strictMode: true },
    },
    {
      diffType: 'technical' as const,
      risk: 'medium' as const,
      method: 'pymupdf-text-block',
      oldPage: 1,
      newPage: 1,
      oldText: '保险金额：100,000.00',
      newText: '保险金额：100,000.00',
      oldBBox: { x: 10, y: 30, w: 25, h: 4 },
      newBBox: { x: 10, y: 30, w: 25, h: 4 },
      evidence: { kind: 'font', oldSize: 10.5, newSize: 11.0, strictMode: true },
    },
    {
      diffType: 'layout' as const,
      risk: 'high' as const,
      method: 'strict-doc-spec',
      oldPage: null,
      newPage: 1,
      oldText: 'ISO B5 横版 (708.66×498.90 pt)',
      newText: '目标文档第 1 页实际为 A4 (595.28×841.89 pt)',
      oldBBox: null,
      newBBox: null,
      evidence: { kind: 'page_geometry', subKind: 'document_spec_mismatch', strictMode: true },
    },
  ];
  const tolerantPlain = mixed.map((d) => ({
    ...d,
    evidence: { ...d.evidence, strictMode: undefined },
  }));
  // Tolerant mode filters pure layout shift / font / page_geometry diffs
  assert.equal(filterSidebarEngineDiffs(tolerantPlain, 'policy_contract', 'tolerant').length, 0);
  // Strict mode preserves ALL 3 diffs (even on product_manual!)
  assert.equal(filterSidebarEngineDiffs(mixed, 'policy_contract', 'strict').length, 3);
  assert.equal(filterSidebarEngineDiffs(mixed, 'product_manual', 'strict').length, 3);
});

test('P0 page mapping diagnostics distinguish confirmed-via-fallback from genuine unresolved ambiguity', () => {
  const confirmedFallback = makeMinimalTask({
    summary: {
      ...makeMinimalTask().summary,
      pageMappingSummary: {
        totalPairs: 48,
        confirmedCount: 45,
        fallbackConfirmedCount: 3,
        reorderedCount: 0,
        addedCount: 0,
        missingCount: 0,
        splitMergeCount: 0,
        ambiguousCount: 0,
        unreadableCount: 0,
        uncertainDetails: [],
      },
    },
  });
  const fbBadge = summarizePageMappingBadge(confirmedFallback);
  assert.ok(fbBadge);
  assert.equal(fbBadge.tone, 'neutral');
  assert.match(fbBadge.label, /确定性回退确认 3 页/);

  const genuineAmbiguity = makeMinimalTask({
    summary: {
      ...makeMinimalTask().summary,
      pageMappingSummary: {
        totalPairs: 10,
        confirmedCount: 9,
        fallbackConfirmedCount: 0,
        reorderedCount: 0,
        addedCount: 0,
        missingCount: 0,
        splitMergeCount: 0,
        ambiguousCount: 1,
        unreadableCount: 0,
        uncertainDetails: [
          {
            oldPages: [5],
            newPages: [5],
            score: 0.88,
            mappingStatus: 'ambiguous_manual_review',
            fallbackAttempted: 'deterministic_rivals_unresolved',
            reason: '存在高度相似竞争页',
            topCandidates: [
              { oldPage: 5, newPage: 5, score: 0.88 },
              { oldPage: 5, newPage: 6, score: 0.87 },
            ],
          },
        ],
      },
    },
  });
  const warnBadge = summarizePageMappingBadge(genuineAmbiguity);
  assert.ok(warnBadge);
  assert.equal(warnBadge.tone, 'warning');
  assert.match(warnBadge.label, /页码映射复核：1 页/);
  assert.match(warnBadge.title, /基准 P\.5/);

  const diag = formatPageMappingDiagnostic({
    oldPage: 5,
    newPage: 5,
    evidence: {
      kind: 'uncertain',
      reason: '存在高度相似竞争页',
      fallbackAttempted: 'imagemask_1bit_checked',
      topCandidates: [
        { oldPage: 5, newPage: 5, score: 0.88 },
        { oldPage: 5, newPage: 6, score: 0.87 },
      ],
    },
  });
  assert.ok(diag);
  assert.match(diag, /目标 P\.5\(0\.88\)/);
  assert.match(diag, /1-bit ImageMask 确定性核验/);
});






import test from 'node:test';
import assert from 'node:assert/strict';
import { normalizeEngineV31ViewModel } from './engineV31Contract.ts';
import type { PdfCompareTask } from '../types/pdfCompare.ts';

function makeBaseTask(overrides: Partial<PdfCompareTask> = {}): PdfCompareTask {
  return {
    id: 'TASK-E1-001',
    status: 'SUCCEEDED',
    verdict: '需复核',
    verdictCode: 'REVIEW_REQUIRED',
    finalVerdict: 'REVIEW_REQUIRED',
    coreFieldVerdict: 'PASS',
    documentVerdict: 'REVIEW_REQUIRED',
    engineVersion: 'engine-v3.1-accuracy-rc1',
    coverageContractVersion: 'coverage-contract-v3.1',
    irSchemaVersion: 'diff-event-ir-v1.0',
    buildIdentity: {
      engineVersion: 'engine-v3.1-accuracy-rc1',
      gitCommitSha: 'abcdef1234567890',
      configHash: '0123456789abcdef',
      dirty: false,
    },
    statement: '需复核',
    createdAt: '2026-12-13T10:00:00Z',
    finishedAt: '2026-12-13T10:00:05Z',
    oldFile: { name: 'old.pdf', size: 1000, sha256: 'a', pageCount: 2, pdfVersion: '1.7' },
    newFile: { name: 'new.pdf', size: 1000, sha256: 'b', pageCount: 2, pdfVersion: '1.7' },
    summary: {
      oldPageCount: 2,
      newPageCount: 2,
      matchedPages: 2,
      addedPages: 0,
      missingPages: 0,
      splitMergeCandidates: 0,
      diffCount: 1,
      highRiskCount: 0,
      reviewCount: 1,
      coverage: {
        text: 'verified',
        tables: 'partially_verified',
        vectors: 'verified',
        images: 'not_present',
        visual: 'partially_verified',
        ocr: 'not_needed',
        qr: 'not_present',
        notes: [],
      },
      coverageCompleteness: {
        contractVersion: 'coverage-contract-v3.1',
        overallRatio: 0.6992,
        passEligible: false,
        blockingUninspectedCount: 0,
        uninspectedRegions: [{ module: 'visual', reason: 'semantic_roi_table_geometry_mismatch', blocking: false }],
      },
    },
    pageMatches: [],
    diffs: [
      {
        id: 'DIFF-001',
        diffType: 'layout',
        risk: 'low',
        confidence: 0.9,
        needsReview: true,
        oldPage: 1,
        newPage: 1,
        oldText: '旧',
        newText: '新',
        oldBBox: null,
        newBBox: null,
        oldBBoxPdf: null,
        newBBoxPdf: null,
        method: 'reflow',
        evidence: {},
      },
    ],
    differenceEvents: [
      {
        eventId: 'EVT-001',
        category: 'layout',
        risk: 'low',
        diffIds: ['DIFF-001'],
        summary: '跨方向重排页',
      },
    ],
    evidenceRelations: [
      { relationId: 'REL-1', sourceEventId: 'EVT-001', targetEventId: 'EVT-002', kind: 'corroborates' },
    ],
    rawEvidences: [{ evidenceId: 'EV-1', eventId: 'EVT-001', channel: 'visual' }],
    evidenceMeta: {
      rawEvidences: { total: 120, inlineCount: 1, truncated: true, nextOffset: 1, externalized: true },
    },
    unresolvedConflicts: [{ conflictId: 'CONF-1', eventId: 'EVT-001', reason: 'detector_disagreement' }],
    layoutHealth: { oldCount: 0, newCount: 1, newAccidentsCount: 1 },
    limitations: [],
    error: '',
    reviews: {},
    ...overrides,
  };
}

test('E1 normalizes Engine v3.1 differenceEvents, relations trace, truncation metadata & buildIdentity', () => {
  const vm = normalizeEngineV31ViewModel(makeBaseTask());
  assert.ok(vm);
  assert.equal(vm.usingLegacyFallback, false);
  assert.equal(vm.finalVerdict, 'REVIEW_REQUIRED');
  assert.equal(vm.coverageContractVersion, 'coverage-contract-v3.1');
  assert.equal(vm.irSchemaVersion, 'diff-event-ir-v1.0');
  assert.equal(vm.buildIdentity?.configHash, '0123456789abcdef');
  assert.equal(vm.differenceEvents.length, 1);
  assert.equal(vm.relationsByEventId['EVT-001']?.length, 1);
  assert.equal(vm.rawEvidencesMeta.truncated, true);
  assert.equal(vm.rawEvidencesMeta.total, 120);
  assert.equal(vm.rawEvidencesMeta.nextOffset, 1);
  assert.equal(vm.coverageCompleteness?.passEligible, false);
  assert.equal(vm.coverageCompleteness?.blockingUninspectedCount, 0);
  assert.equal(vm.layoutHealth?.newAccidentsCount, 1);
  assert.equal(vm.unresolvedConflicts.length, 1);
});

test('E1 falls back cleanly to legacy diffs[] when differenceEvents is absent', () => {
  const vm = normalizeEngineV31ViewModel(
    makeBaseTask({
      differenceEvents: undefined,
      evidenceRelations: undefined,
      rawEvidences: undefined,
      evidenceMeta: undefined,
      unresolvedConflicts: undefined,
    })
  );
  assert.ok(vm);
  assert.equal(vm.usingLegacyFallback, true);
  assert.equal(vm.differenceEvents.length, 1);
  assert.equal(vm.differenceEvents[0].eventId, 'DIFF-001');
  assert.equal(vm.rawEvidencesMeta.truncated, false);
});


test('E1 classifies 401, 403, SHA-256 corruption, and network retryable errors cleanly', async () => {
  const { classifyEvidenceLoadError } = await import('./engineV31Contract.ts');
  assert.equal(classifyEvidenceLoadError(401).kind, 'unauthenticated');
  assert.equal(classifyEvidenceLoadError(403).kind, 'forbidden');
  assert.equal(classifyEvidenceLoadError(403).retryable, false);
  const corrupt = classifyEvidenceLoadError(500, 'evidence_integrity_corrupted');
  assert.equal(corrupt.kind, 'integrity_corrupted');
  assert.equal(corrupt.retryable, false);
  const net = classifyEvidenceLoadError(503, 'service_unavailable');
  assert.equal(net.kind, 'network');
  assert.equal(net.retryable, true);
});

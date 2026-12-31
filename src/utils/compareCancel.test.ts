import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';

import {
  resolveCompareVerdictDisplay,
  shouldIncludeLocalComparisonDiffs,
  shouldShowSidebarDiffPanel,
} from './pdfCompareHelpers';
import { DEFAULT_PHASE1_CAPABILITIES } from '../types/unifiedCompare';

test('PDF compare helpers handle cancelled enginePhase with strict Fail-Closed semantics', () => {
  assert.equal(shouldShowSidebarDiffPanel('cancelled', null), false);
  assert.equal(shouldIncludeLocalComparisonDiffs('cancelled', null), true);

  const verdict = resolveCompareVerdictDisplay({
    hasUploadedPdf: true,
    isDualReady: true,
    enginePhase: 'cancelled',
    taskVerdict: '无法判定',
    blockerTotal: 0,
    headlineDiffCount: 0,
  });
  assert.equal(verdict.label, '已停止');
  assert.notEqual(verdict.label, '一致');
  assert.ok(verdict.cls.includes('wb-badge'));
});

test('DEFAULT_PHASE1_CAPABILITIES advertises supportsAsync and supportsCancel for all 6 format engines', () => {
  const expectedIds = ['pdf_v31', 'image_v1', 'text_v1', 'markdown_v1', 'structured_v1', 'code_v1'];
  const byId = new Map(DEFAULT_PHASE1_CAPABILITIES.engines.map((e) => [e.engineId, e]));
  for (const id of expectedIds) {
    const cap = byId.get(id);
    assert.ok(cap, `Missing engine capability ${id}`);
    assert.equal(cap.supportsAsync, true, `${id} must support async execution`);
    assert.equal(cap.supportsCancel, true, `${id} must support real cancellation`);
  }
});

test('Unified StopCompareButton is mounted across PDF and all multi-format workbenches per DESIGN.md', () => {
  const stopBtnSrc = fs.readFileSync(path.resolve(process.cwd(), 'src/components/StopCompareButton.tsx'), 'utf-8');
  const multiSrc = fs.readFileSync(path.resolve(process.cwd(), 'src/components/MultiFormatWorkbench.tsx'), 'utf-8');
  const appSrc = fs.readFileSync(path.resolve(process.cwd(), 'src/App.tsx'), 'utf-8');
  const viewerSrc = fs.readFileSync(path.resolve(process.cwd(), 'src/components/RealPdfDualViewer.tsx'), 'utf-8');
  const gateSrc = fs.readFileSync(path.resolve(process.cwd(), 'src/components/PolicyReleaseGateBanner.tsx'), 'utf-8');
  const stripSrc = fs.readFileSync(path.resolve(process.cwd(), 'src/components/GenericPdfOverviewStrip.tsx'), 'utf-8');

  assert.ok(stopBtnSrc.includes('wb-btn-danger-ghost'), 'StopCompareButton must use DESIGN.md danger-ghost button class');
  assert.ok(stopBtnSrc.includes('停止对比'), 'StopCompareButton default label must be 停止对比');

  assert.ok(multiSrc.includes('async: true'), 'MultiFormatWorkbench must submit native comparisons asynchronously');
  assert.ok(multiSrc.includes('cancelCompareTask'), 'MultiFormatWorkbench must invoke backend cancelCompareTask');
  assert.ok(multiSrc.includes('<StopCompareButton'), 'MultiFormatWorkbench must render unified StopCompareButton');

  assert.ok(appSrc.includes('cancelPdfCompareTask'), 'App.tsx must invoke real backend cancelPdfCompareTask');
  assert.ok(appSrc.includes('handleStopPdfCompare'), 'App.tsx must expose active PDF stop handler');
  assert.ok(viewerSrc.includes('<StopCompareButton'), 'RealPdfDualViewer must render StopCompareButton while running');
  assert.ok(gateSrc.includes('<StopCompareButton'), 'PolicyReleaseGateBanner must render StopCompareButton while running');
  assert.ok(stripSrc.includes('<StopCompareButton'), 'GenericPdfOverviewStrip must render StopCompareButton while running');
});

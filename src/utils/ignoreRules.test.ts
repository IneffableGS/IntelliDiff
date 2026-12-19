import test from 'node:test';
import assert from 'node:assert/strict';
import {
  applyIgnoreRulesClient,
  checkHardGuardForDiff,
  describeTolerance,
  isProtectedFieldKey,
  validateFieldRuleKey,
  validateRegionRuleInput,
} from './ignoreRules.ts';
import type { IgnoreRule, ThreeWayFieldCheck } from '../types/contract.ts';
import type { PdfCompareDiff } from '../types/pdfCompare.ts';

const baseRule = (over: Partial<IgnoreRule>): IgnoreRule => ({
  id: 'IR-01',
  name: 'rule',
  ruleType: 'field',
  templatePrefix: '',
  fieldKey: '',
  page: null,
  x1: null,
  y1: null,
  x2: null,
  y2: null,
  tolerance: 1,
  enabled: true,
  reason: '合理变化',
  createdBy: 'tester',
  createdAt: null,
  updatedAt: null,
  ...over,
});

test('applyIgnoreRulesClient exempts low-risk matching templatePrefix field checks and region bbox', () => {
  const rules: IgnoreRule[] = [
    baseRule({
      id: 'IR-FLD',
      name: '页眉备注忽略',
      ruleType: 'field',
      templatePrefix: '8600',
      fieldKey: 'HeaderNote',
    }),
    baseRule({
      id: 'IR-REG',
      name: '底部水印容差',
      ruleType: 'region',
      page: 2,
      x1: 0.5,
      y1: 0.7,
      x2: 0.9,
      y2: 0.95,
      tolerance: 0.15,
    }),
  ];

  const checks: ThreeWayFieldCheck[] = [
    {
      id: 'c1',
      fieldKey: 'HeaderNote',
      fieldLabel: '页眉备注',
      xmlXPath: '',
      xmlValue: '',
      oldPdfValue: '旧版页眉样式',
      newPdfValue: '新版页眉样式',
      status: 'NEW_PLATFORM_ERR',
      severity: 'major',
      page: 1,
      note: 'diff',
    },
    {
      id: 'c2',
      fieldKey: 'Amnt',
      fieldLabel: '保险金额',
      xmlXPath: '',
      xmlValue: '',
      oldPdfValue: '100',
      newPdfValue: '200',
      status: 'NEW_PLATFORM_ERR',
      severity: 'blocker',
      page: 1,
      note: 'diff',
    },
  ];

  const engineDiffs: PdfCompareDiff[] = [
    {
      id: 'D1',
      diffType: 'graphic',
      risk: 'medium',
      confidence: 0.9,
      needsReview: true,
      oldPage: 2,
      newPage: 2,
      oldText: '',
      newText: '',
      oldBBox: { x: 60, y: 75, w: 15, h: 10 },
      newBBox: { x: 60, y: 75, w: 15, h: 10 },
      oldBBoxPdf: null,
      newBBoxPdf: null,
      method: 'visual',
      evidence: { ssimAfter: 0.92 },
    },
    {
      id: 'D2',
      diffType: 'graphic',
      risk: 'high',
      confidence: 0.9,
      needsReview: true,
      oldPage: 2,
      newPage: 2,
      oldText: '',
      newText: '',
      oldBBox: { x: 60, y: 75, w: 15, h: 10 },
      newBBox: { x: 60, y: 75, w: 15, h: 10 },
      oldBBoxPdf: null,
      newBBoxPdf: null,
      method: 'visual',
      evidence: { ssimAfter: 0.5 },
    },
  ];

  const matched = applyIgnoreRulesClient(
    rules,
    { policyNo: '8600999' },
    checks,
    engineDiffs
  );
  assert.equal(matched.exemptedCount, 2);
  assert.equal(matched.checks[0].exempted, true);
  assert.equal(matched.checks[1].exempted, undefined);
  assert.equal(matched.engineDiffs[0].exempted, true);
  assert.equal(matched.engineDiffs[1].exempted, undefined);

  // Prefix mismatch keeps HeaderNote non-exempt
  const other = applyIgnoreRulesClient(
    rules,
    { policyNo: '9900111' },
    checks,
    []
  );
  assert.equal(other.checks[0].exempted, undefined);
});

test('applyIgnoreRulesClient enforces Fail-Closed hard guards matching backend', () => {
  const rules: IgnoreRule[] = [
    baseRule({ id: 'IR-ALL', ruleType: 'region', page: null, x1: 0, y1: 0, x2: 1, y2: 1, tolerance: 1 }),
    baseRule({ id: 'IR-TXT', ruleType: 'field', fieldKey: 'ClauseRemark' }),
  ];

  const diffs: PdfCompareDiff[] = [
    // Numeric change must NOT be exempted
    {
      id: 'D-NUM',
      diffType: 'text',
      risk: 'medium',
      confidence: 0.95,
      needsReview: true,
      oldPage: 1,
      newPage: 1,
      oldText: '等待期 90 天',
      newText: '等待期 180 天',
      oldBBox: { x: 10, y: 10, w: 20, h: 5 },
      newBBox: { x: 10, y: 10, w: 20, h: 5 },
      oldBBoxPdf: null,
      newBBoxPdf: null,
      method: 'text',
      evidence: {},
    },
    // Negation polarity flip must NOT be exempted
    {
      id: 'D-NEG',
      diffType: 'text',
      risk: 'medium',
      confidence: 0.95,
      needsReview: true,
      fieldKey: 'ClauseRemark',
      oldPage: 1,
      newPage: 1,
      oldText: '本公司承担保险责任',
      newText: '本公司不承担保险责任',
      oldBBox: { x: 10, y: 20, w: 20, h: 5 },
      newBBox: { x: 10, y: 20, w: 20, h: 5 },
      oldBBoxPdf: null,
      newBBoxPdf: null,
      method: 'text',
      evidence: {},
    },
    // Stamp graphic must NOT be exempted
    {
      id: 'D-STAMP',
      diffType: 'graphic',
      risk: 'medium',
      confidence: 0.9,
      needsReview: true,
      fieldLabel: '公司公章',
      oldPage: 1,
      newPage: 1,
      oldText: '',
      newText: '',
      oldBBox: { x: 50, y: 50, w: 15, h: 15 },
      newBBox: { x: 50, y: 50, w: 15, h: 15 },
      oldBBoxPdf: null,
      newBBoxPdf: null,
      method: 'visual',
      evidence: { kind: 'stamp' },
    },
  ];

  const res = applyIgnoreRulesClient(rules, {}, [], diffs);
  assert.equal(res.exemptedCount, 0);
  assert.equal(res.engineDiffs.every((d) => !d.exempted), true);
  assert.equal(checkHardGuardForDiff(diffs[0]), 'hard_guard:numeric');
  assert.equal(checkHardGuardForDiff(diffs[1]), 'hard_guard:negation_polarity');
  assert.equal(checkHardGuardForDiff(diffs[2]), 'hard_guard:stamp');
});

test('abolishes 2-char broad substring matching and validates rule inputs', () => {
  assert.equal(isProtectedFieldKey('ContNo'), true);
  assert.equal(isProtectedFieldKey('Amnt'), true);
  assert.equal(isProtectedFieldKey('HeaderNote'), false);

  assert.ok(validateFieldRuleKey('Amnt'));
  assert.ok(validateFieldRuleKey('生效日期'));
  assert.ok(validateFieldRuleKey('电子签名'));
  assert.ok(validateFieldRuleKey('备注')); // < 4 Chinese chars rejected
  assert.equal(validateFieldRuleKey('PrintTime'), null);
  assert.equal(validateFieldRuleKey('页眉流水编号'), null);

  assert.ok(
    validateRegionRuleInput({ page: '1', x1: '0.8', y1: '0.1', x2: '0.2', y2: '0.5', tolerance: '0.5' })
  );
  assert.equal(
    validateRegionRuleInput({ page: '0', x1: '0.0', y1: '0.92', x2: '1.0', y2: '1.0', tolerance: '0.15' }),
    null
  );
  assert.equal(describeTolerance(1), '区域内完全忽略');
});

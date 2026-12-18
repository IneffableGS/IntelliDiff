import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import {
  formatBatchActorLabel,
  formatBatchEventDisplay,
  formatBatchJobDisplayName,
  formatBatchSourceLabel,
  formatBatchStatusLabel,
  formatBatchTriggerLabel,
  formatEventLevelLabel,
  formatFormatFamilyLabel,
  formatJobTypeLabel,
  formatSkipReasonLabel,
  formatVerdictLabel,
  formatVerificationSourceLabel,
  formatVerifyEngineLabel,
} from './displayNaming';

interface ContractVectors {
  legacyDisplayCases: Array<{
    rawName: string;
    trigger?: string;
    jobType?: string;
    expected: string;
  }>;
  sourceCases: Record<string, string>;
  triggerCases: Record<string, string>;
  actorCases: Record<string, string>;
}

test('displayNaming matches shared cross-stack naming-contract-vectors.json 1:1', () => {
  const vectorsPath = path.resolve(process.cwd(), 'docs/naming-contract-vectors.json');
  const vectors = JSON.parse(fs.readFileSync(vectorsPath, 'utf-8')) as ContractVectors;

  for (const item of vectors.legacyDisplayCases) {
    assert.equal(
      formatBatchJobDisplayName(item.rawName, {
        trigger: item.trigger,
        jobType: item.jobType,
      }),
      item.expected
    );
  }
  for (const [code, expected] of Object.entries(vectors.sourceCases)) {
    assert.equal(formatBatchSourceLabel(code), expected);
  }
  for (const [code, expected] of Object.entries(vectors.triggerCases)) {
    assert.equal(formatBatchTriggerLabel(code), expected);
  }
  for (const [code, expected] of Object.entries(vectors.actorCases)) {
    assert.equal(formatBatchActorLabel(code), expected);
  }
});

test('displayNaming preserves strict semantic distinctions without masking technical facts', () => {
  // Coverage vs indeterminacy vs execution error vs content mismatch
  assert.equal(formatVerdictLabel('PASS'), '一致');
  assert.equal(formatVerdictLabel('FAIL'), '不一致');
  assert.equal(formatVerdictLabel('ERROR'), '执行异常');
  assert.equal(formatVerdictLabel('REVIEW_REQUIRED'), '需复核');
  assert.equal(formatVerdictLabel('PENDING_RETEST'), '待复测');
  assert.equal(formatVerdictLabel('INCOMPLETE'), '覆盖不全');
  assert.equal(formatVerdictLabel('INDETERMINATE'), '无法判定');

  // Verify engines honestly preserve fallback state
  assert.equal(formatVerifyEngineLabel('ai_final'), 'AI 终验');
  assert.equal(formatVerifyEngineLabel('ai_base'), 'AI 基座终验');
  assert.equal(formatVerifyEngineLabel('rule_fallback'), '规则降级终验');
  assert.equal(formatVerifyEngineLabel('local_ocr_preview'), '本地 OCR 预览');

  // Unified statuses, sources, skip reasons, job types, format families
  assert.equal(formatBatchStatusLabel('COMPLETED_WITH_ERRORS'), '完成（含异常）');
  assert.equal(formatBatchStatusLabel('FAILED'), '执行失败');
  assert.equal(formatVerificationSourceLabel('BATCH_S3'), '批量核验');
  assert.equal(formatVerificationSourceLabel('MANUAL'), '手工核验');
  assert.equal(formatSkipReasonLabel('EMPTY_EDOR_URL'), '目标文档链接为空');
  assert.equal(formatJobTypeLabel('CONTRACT_COMPARE'), '保单核验');
  assert.equal(formatFormatFamilyLabel('image'), '图片');
  assert.equal(formatEventLevelLabel('warning'), '警告');
  assert.equal(formatEventLevelLabel('error'), '异常');
});

test('formatBatchEventDisplay layers business summary while retaining raw technical string', () => {
  const res = formatBatchEventDisplay(
    '扫描完成（青云旧件 + Oracle EDOR_URL），写入 PUB_EMAIL_SEND 状态'
  );
  assert.equal(res.hasTechnicalDiff, true);
  assert.equal(res.summary, '扫描完成（对象存储基准文档 + Oracle 目标文档链接），写入 邮件投递表 状态');
  assert.equal(res.raw, '扫描完成（青云旧件 + Oracle EDOR_URL），写入 PUB_EMAIL_SEND 状态');

  const clean = formatBatchEventDisplay('批量核验已完成，共处理 12 份保单');
  assert.equal(clean.hasTechnicalDiff, false);
  assert.equal(clean.summary, '批量核验已完成，共处理 12 份保单');
});

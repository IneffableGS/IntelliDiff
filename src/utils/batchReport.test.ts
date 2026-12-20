import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import {
  BATCH_REPORT_SCOPE,
  BATCH_REPORT_VERSION,
  buildFallbackBatchReport,
  CoreFieldCheckInput,
  evaluateCoreFieldsConsistency,
  filterBatchReportPolicies,
  formatBatchReportJson,
  redactBatchReport,
} from './batchReport';
import type { BatchFinding, BatchJob, BatchJobItem } from '../types/batch';

describe('evaluateCoreFieldsConsistency', () => {
  it('marks policy CONSISTENT when all focused core fields match', () => {
    const checks: CoreFieldCheckInput[] = [
      {
        fieldKey: 'policy_no',
        fieldLabel: '保单号',
        oldPdfValue: 'P001',
        newPdfValue: 'P001',
        status: 'MATCH',
      },
      {
        fieldKey: 'total_premium',
        fieldLabel: '合计保险费',
        oldPdfValue: '12000.00',
        newPdfValue: '12000.00',
        status: 'MATCH',
      },
      {
        fieldKey: 'print_date',
        fieldLabel: '打印日期',
        oldPdfValue: '2026-01-01',
        newPdfValue: '2026-01-02',
        status: 'BOTH_DIFF',
      },
    ];

    const res = evaluateCoreFieldsConsistency(checks, ['policy_no', 'total_premium']);
    assert.equal(res.consistent, true);
    assert.equal(res.verdict, 'CONSISTENT');
    assert.equal(res.verdictLabel, '一致');
    assert.deepEqual(res.coreFieldSummary, { total: 2, matched: 2, exempted: 0, diff: 0 });
    assert.equal(res.diffCoreFields.length, 0);
  });

  it('marks policy CONSISTENT when a core field diff is explicitly exempted', () => {
    const checks: CoreFieldCheckInput[] = [
      {
        fieldKey: 'policy_no',
        fieldLabel: '保单号',
        oldPdfValue: 'P001',
        newPdfValue: 'P001',
        status: 'MATCH',
      },
      {
        fieldKey: 'effective_date',
        fieldLabel: '合同生效日',
        oldPdfValue: '2026-01-01',
        newPdfValue: '2026年01月01日',
        status: 'BOTH_DIFF',
        exempted: true,
        exemptReason: '日期格式白名单',
      },
    ];

    const res = evaluateCoreFieldsConsistency(checks, ['policy_no', 'effective_date']);
    assert.equal(res.consistent, true);
    assert.equal(res.verdict, 'CONSISTENT');
    assert.deepEqual(res.coreFieldSummary, { total: 2, matched: 1, exempted: 1, diff: 0 });
  });

  it('marks policy INCONSISTENT when any core field differs and is not exempted', () => {
    const checks: CoreFieldCheckInput[] = [
      {
        fieldKey: 'policy_no',
        fieldLabel: '保单号',
        oldPdfValue: 'P001',
        newPdfValue: 'P001',
        status: 'MATCH',
      },
      {
        fieldKey: 'sum_insured',
        fieldLabel: '基本保险金额',
        oldPdfValue: '500000',
        newPdfValue: '400000',
        status: 'NEW_PLATFORM_DIFF',
      },
    ];

    const res = evaluateCoreFieldsConsistency(checks, ['policy_no', 'sum_insured']);
    assert.equal(res.consistent, false);
    assert.equal(res.verdict, 'INCONSISTENT');
    assert.equal(res.verdictLabel, '不一致');
    assert.equal(res.diffCoreFields.length, 1);
    assert.equal(res.diffCoreFields[0].fieldKey, 'sum_insured');
  });
});

describe('buildFallbackBatchReport & filterBatchReportPolicies', () => {
  const sampleJob: BatchJob = {
    id: 'job-20261208-01',
    name: '晨间批量核对',
    createdAt: '2026-12-08T01:00:00Z',
    updatedAt: '2026-12-08T01:05:00Z',
    startedAt: '2026-12-08T01:00:05Z',
    finishedAt: '2026-12-08T01:05:00Z',
    trigger: 'SCHEDULE',
    status: 'COMPLETED_WITH_ERRORS',
    s3Prefix: 'pdf-verify/',
    totalItems: 3,
    successItems: 2,
    failedItems: 1,
    errorSummary: '',
  };

  const sampleItems: BatchJobItem[] = [
    {
      id: 'item-1',
      jobId: sampleJob.id,
      policyNo: 'POL-001',
      status: 'SUCCESS',
      s3Uri: '',
      xmlKey: '',
      oldPdfKey: 'old/POL-001.pdf',
      newPdfKey: 'new/POL-001.pdf',
      mode: 'PDF_ONLY',
      verificationRecordId: 'rec-1',
      errorMessage: '',
      createdAt: '2026-12-08T01:00:05Z',
      updatedAt: '2026-12-08T01:01:00Z',
      finishedAt: '2026-12-08T01:01:00Z',
      outcome: 'FAIL',
      severity: 'blocker',
    },
    {
      id: 'item-2',
      jobId: sampleJob.id,
      policyNo: 'POL-002',
      status: 'SUCCESS',
      s3Uri: '',
      xmlKey: '',
      oldPdfKey: 'old/POL-002.pdf',
      newPdfKey: 'new/POL-002.pdf',
      mode: 'PDF_ONLY',
      verificationRecordId: 'rec-2',
      errorMessage: '',
      createdAt: '2026-12-08T01:01:00Z',
      updatedAt: '2026-12-08T01:02:00Z',
      finishedAt: '2026-12-08T01:02:00Z',
      outcome: 'FAIL',
      severity: 'blocker',
    },
    {
      id: 'item-3',
      jobId: sampleJob.id,
      policyNo: 'POL-003',
      status: 'FAILED',
      s3Uri: '',
      xmlKey: '',
      oldPdfKey: 'old/POL-003.pdf',
      newPdfKey: '',
      mode: 'PDF_ONLY',
      verificationRecordId: null,
      errorMessage: '下载超时',
      createdAt: '2026-12-08T01:02:00Z',
      updatedAt: '2026-12-08T01:03:00Z',
      finishedAt: '2026-12-08T01:03:00Z',
    },
  ];

  const sampleFindings: BatchFinding[] = [
    // Non-core visual/layout diff on POL-001 -> must NOT mark POL-001 inconsistent
    {
      id: 'f-noncore',
      jobId: sampleJob.id,
      itemId: 'item-1',
      policyNo: 'POL-001',
      verificationRecordId: 'rec-1',
      fieldKey: 'visual_footer',
      fieldLabel: '页脚视觉偏移',
      section: '页面视觉',
      oldValue: '',
      newValue: '',
      xmlValue: '',
      diffType: 'format',
      severity: 'blocker',
      needsReview: false,
      basis: '视觉像素差异',
      status: 'open',
    },
    // Core field diff on POL-002 -> must mark POL-002 INCONSISTENT
    {
      id: 'f-core',
      jobId: sampleJob.id,
      itemId: 'item-2',
      policyNo: 'POL-002',
      verificationRecordId: 'rec-2',
      fieldKey: 'total_premium',
      fieldLabel: '合计保险费',
      section: '核心保单字段',
      oldValue: '10000.00',
      newValue: '10500.00',
      xmlValue: '',
      diffType: 'modified',
      severity: 'blocker',
      positionJson: { source: 'core_field_check', status: 'BOTH_DIFF' },
      needsReview: true,
      basis: '金额不一致',
      status: 'open',
    },
  ];

  it('enforces unified final verdict (ADR-03): non-core blocker findings fail policy and map to P1', () => {
    const report = buildFallbackBatchReport(sampleJob, sampleItems, sampleFindings, [
      'policy_no',
      'total_premium',
    ]);

    assert.equal(report.reportVersion, BATCH_REPORT_VERSION);
    assert.equal(report.reportScope, BATCH_REPORT_SCOPE);
    assert.equal(report.summary.totalPolicies, 3);
    assert.equal(report.summary.comparedPolicies, 2);
    assert.equal(report.summary.consistentPolicies, 0);
    assert.equal(report.summary.inconsistentPolicies, 2);
    assert.equal(report.summary.failPolicies, 2);
    assert.equal(report.summary.p1AlertPolicies, 2);
    assert.equal(report.summary.failedPolicies, 1);
    assert.equal(report.summary.consistencyRate, 0);

    const p1 = report.policies.find((p) => p.policyNo === 'POL-001');
    const p2 = report.policies.find((p) => p.policyNo === 'POL-002');
    const p3 = report.policies.find((p) => p.policyNo === 'POL-003');
    assert.equal(p1?.coreFieldVerdict, 'PASS');
    assert.equal(p1?.documentVerdict, 'FAIL');
    assert.equal(p1?.finalVerdict, 'FAIL');
    assert.equal(p1?.alertLevel, 'P1');
    assert.equal(p1?.verdict, 'INCONSISTENT');
    assert.equal(p1?.consistent, false);
    assert.equal(p2?.finalVerdict, 'FAIL');
    assert.equal(p2?.alertLevel, 'P1');
    assert.equal(p2?.verdict, 'INCONSISTENT');
    assert.equal(p2?.consistent, false);
    assert.equal(p2?.diffCoreFields.length, 1);
    assert.equal(p3?.verdict, 'FAILED');
    assert.equal(p3?.finalVerdict, 'INCOMPLETE');
    assert.equal(p3?.alertLevel, 'P1');
    assert.equal(p3?.consistent, false);

    const onlyInconsistent = filterBatchReportPolicies(report, 'inconsistent');
    assert.deepEqual(
      onlyInconsistent.policies.map((p) => p.policyNo),
      ['POL-001', 'POL-002', 'POL-003']
    );

    const onlyConsistent = filterBatchReportPolicies(report, 'consistent');
    assert.deepEqual(
      onlyConsistent.policies.map((p) => p.policyNo),
      []
    );

    const parsed = JSON.parse(formatBatchReportJson(onlyInconsistent));
    assert.equal(parsed.reportScope, 'unified_final_verdict');
    assert.equal(parsed.policies.length, 3);
  });
});

describe('redactBatchReport', () => {
  it('strips all core field values and generates per-diff-page summaries', () => {
    const base = buildFallbackBatchReport(
      {
        id: 'BJ-RED-TEST',
        createdAt: '2026-12-20T00:00:00Z',
        updatedAt: '2026-12-20T00:00:00Z',
        startedAt: '2026-12-20T00:00:00Z',
        finishedAt: '2026-12-20T00:01:00Z',
        trigger: 'MANUAL',
        status: 'COMPLETED',
        s3Prefix: 'pdf/',
        totalItems: 1,
        successItems: 1,
        failedItems: 0,
        errorSummary: '',
      },
      [
        {
          id: 'BI-1',
          jobId: 'BJ-RED-TEST',
          policyNo: 'POL-TEST-1',
          status: 'SUCCESS',
          s3Uri: '',
          xmlKey: '',
          oldPdfKey: '',
          newPdfKey: '',
          mode: 'compare',
          verificationRecordId: 'VR-1',
          errorMessage: '',
          createdAt: '2026-12-20T00:00:00Z',
          updatedAt: '2026-12-20T00:00:00Z',
          finishedAt: '2026-12-20T00:01:00Z',
          outcome: 'FAIL',
        },
      ],
      [
        {
          id: 'F-1',
          jobId: 'BJ-RED-TEST',
          itemId: 'BI-1',
          verificationRecordId: 'VR-1',
          fieldKey: 'Amnt',
          fieldLabel: '基本保额',
          section: '核心保单字段',
          oldValue: '500000',
          newValue: '600000',
          xmlValue: '500000',
          diffType: 'modified',
          severity: 'high',
          oldPage: 2,
          newPage: 2,
          needsReview: true,
          basis: '旧值 500000 与新值 600000 不一致',
          status: 'open',
        },
      ]
    );

    const redacted = redactBatchReport(base);
    assert.equal(redacted.redacted, true);
    assert.equal(redacted.reportMode, 'redacted');
    const pol = redacted.policies[0];
    assert.equal(pol.coreFields[0].oldValue, undefined);
    assert.equal(pol.coreFields[0].newValue, undefined);
    assert.equal(pol.coreFields[0].consistent, false);
    assert.equal(pol.diffPageCount, 1);
    assert.equal(pol.pageDiffSummaries?.[0].pageLabel, '第 2 页');
    const serialized = formatBatchReportJson(redacted);
    assert.equal(serialized.includes('500000'), false);
    assert.equal(serialized.includes('600000'), false);
  });
});

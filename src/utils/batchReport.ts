import {
  BatchFinding,
  BatchJob,
  BatchJobItem,
  BatchJobReport,
  BatchReportCoreField,
  BatchReportCoreFieldSummary,
  BatchReportMode,
  BatchReportPageDiffSummary,
  BatchReportPolicyItem,
  CanonicalAlertLevel,
  CanonicalFinalVerdict,
} from '../types/batch';

export interface CoreFieldCheckInput {
  fieldKey: string;
  fieldLabel?: string;
  oldPdfValue?: string;
  newPdfValue?: string;
  status?: string;
  page?: number | null;
  oldPage?: number | null;
  newPage?: number | null;
  note?: string;
  exempted?: boolean;
  exemptReason?: string;
}

export const BATCH_REPORT_VERSION = '1.1';
export const BATCH_REPORT_SCOPE = 'unified_final_verdict';
export const BATCH_REPORT_SCOPE_RULE =
  '全局统一最终裁决口径（FAIL > INCOMPLETE > REVIEW_REQUIRED > PASS）：核心字段、全文高风险差异与覆盖度完整性共同决定最终裁决与告警等级';

export type BatchReportFilterMode = 'all' | 'inconsistent' | 'consistent';

const VERDICT_PRIORITY: Record<CanonicalFinalVerdict, number> = {
  PASS: 1,
  REVIEW_REQUIRED: 2,
  INCOMPLETE: 3,
  FAIL: 4,
};

export const FINAL_VERDICT_LABELS: Record<CanonicalFinalVerdict, string> = {
  PASS: '一致',
  FAIL: '不一致',
  REVIEW_REQUIRED: '需复核',
  INCOMPLETE: '无法判定',
};

export function normalizeFinalVerdict(raw: string | null | undefined): CanonicalFinalVerdict {
  const val = String(raw || '').trim();
  if (!val) return 'INCOMPLETE';
  const upper = val.toUpperCase();
  if (upper === 'PASS' || upper === 'CONSISTENT' || val === '一致') return 'PASS';
  if (upper === 'FAIL' || upper === 'INCONSISTENT' || upper === 'HAS_DIFFERENCES' || val === '存在异常' || val === '不一致') {
    return 'FAIL';
  }
  if (
    upper === 'REVIEW_REQUIRED' ||
    upper === 'PENDING_RETEST' ||
    upper === 'NEEDS_REVIEW' ||
    val === '需复核' ||
    val === '待复核' ||
    val === '待复测'
  ) {
    return 'REVIEW_REQUIRED';
  }
  return 'INCOMPLETE';
}

export function combineFinalVerdicts(...verdicts: Array<string | null | undefined>): CanonicalFinalVerdict {
  if (verdicts.length === 0) return 'INCOMPLETE';
  let best: CanonicalFinalVerdict = 'PASS';
  for (const v of verdicts) {
    const norm = normalizeFinalVerdict(v);
    if (VERDICT_PRIORITY[norm] > VERDICT_PRIORITY[best]) {
      best = norm;
    }
  }
  return best;
}

export function alertLevelForFinalVerdict(verdict: string | null | undefined): CanonicalAlertLevel {
  const norm = normalizeFinalVerdict(verdict);
  if (norm === 'FAIL' || norm === 'INCOMPLETE') return 'P1';
  if (norm === 'REVIEW_REQUIRED') return 'P2';
  return 'NONE';
}

export function getFinalVerdictLabel(verdict: string | null | undefined): string {
  return FINAL_VERDICT_LABELS[normalizeFinalVerdict(verdict)];
}

export function resolvePolicyFinalVerdict(policy: BatchReportPolicyItem): CanonicalFinalVerdict | null {
  const execStatus = String(policy.executionStatus || 'SUCCESS').toUpperCase();
  if (execStatus === 'SKIPPED' || execStatus === 'PENDING' || execStatus === 'RUNNING') {
    return null;
  }
  if (policy.finalVerdict) {
    return normalizeFinalVerdict(policy.finalVerdict);
  }
  return normalizeFinalVerdict(policy.verdict);
}

export function resolvePolicyAlertLevel(policy: BatchReportPolicyItem): CanonicalAlertLevel {
  if (policy.alertLevel) return policy.alertLevel;
  const fv = resolvePolicyFinalVerdict(policy);
  return fv ? alertLevelForFinalVerdict(fv) : 'NONE';
}

const CONSISTENT_CHECK_STATUSES = new Set([
  'MATCH',
  'OLD_MATCH_XML_ONLY',
  'NEW_MATCH_XML_ONLY',
  'XML_ONLY',
]);

const EXECUTION_VERDICT_LABELS: Record<string, string> = {
  FAILED: '执行失败',
  INTERRUPTED: '已中断',
  SKIPPED: '已跳过',
  PENDING: '排队中',
  RUNNING: '执行中',
};

export interface CoreFieldEvaluationResult {
  coreFieldVerdict: CanonicalFinalVerdict;
  consistent: boolean;
  verdict: 'CONSISTENT' | 'INCONSISTENT' | 'REVIEW_REQUIRED' | 'INCOMPLETE';
  verdictLabel: string;
  coreFieldSummary: BatchReportCoreFieldSummary;
  coreFields: BatchReportCoreField[];
  diffCoreFields: BatchReportCoreField[];
}

export function evaluateCoreFieldsConsistency(
  checksSnapshot: ReadonlyArray<CoreFieldCheckInput> | null | undefined,
  focusFields?: string[] | null
): CoreFieldEvaluationResult {
  const rawChecks = Array.isArray(checksSnapshot) ? checksSnapshot : [];
  const focusList = Array.isArray(focusFields) && focusFields.length > 0 ? focusFields : null;
  const focusSet = focusList ? new Set(focusList) : null;

  let selected = rawChecks;
  if (focusSet) {
    const overlap = rawChecks.filter((c) => focusSet.has(String(c.fieldKey || '')));
    if (overlap.length > 0) {
      selected = overlap;
    }
  }

  const coreFields: BatchReportCoreField[] = [];
  const diffCoreFields: BatchReportCoreField[] = [];
  let matchedCount = 0;
  let exemptedCount = 0;

  for (const check of selected) {
    const fieldKey = String(check.fieldKey || '');
    const fieldLabel = String(check.fieldLabel || fieldKey);
    const rawStatus = String(check.status || '');
    const exempted = Boolean(check.exempted);
    const isMatch = CONSISTENT_CHECK_STATUSES.has(rawStatus);
    const isConsistent = isMatch || exempted;

    if (exempted) {
      exemptedCount += 1;
    } else if (isMatch) {
      matchedCount += 1;
    }

    const entry: BatchReportCoreField = {
      fieldKey,
      fieldLabel,
      oldValue: String(check.oldPdfValue || ''),
      newValue: String(check.newPdfValue || ''),
      consistent: isConsistent,
      status: exempted ? 'EXEMPTED' : isMatch ? 'MATCH' : rawStatus || 'DIFF',
      rawStatus,
      exempted,
      oldPage: check.oldPage ?? check.page ?? null,
      newPage: check.newPage ?? check.page ?? null,
      note: String(check.exemptReason || check.note || ''),
    };
    coreFields.push(entry);
    if (!isConsistent) {
      diffCoreFields.push(entry);
    }
  }

  let hasFail = false;
  let hasReview = false;
  for (const check of diffCoreFields) {
    if (check.rawStatus === 'OLD_PLATFORM_DIFF') {
      hasReview = true;
    } else {
      hasFail = true;
    }
  }
  const coreFieldVerdict: CanonicalFinalVerdict = hasFail
    ? 'FAIL'
    : hasReview
      ? 'REVIEW_REQUIRED'
      : 'PASS';
  const consistent = coreFieldVerdict === 'PASS';
  return {
    coreFieldVerdict,
    consistent,
    verdict: consistent ? 'CONSISTENT' : coreFieldVerdict === 'REVIEW_REQUIRED' ? 'REVIEW_REQUIRED' : 'INCONSISTENT',
    verdictLabel: FINAL_VERDICT_LABELS[coreFieldVerdict],
    coreFieldSummary: {
      total: coreFields.length,
      matched: matchedCount,
      exempted: exemptedCount,
      diff: diffCoreFields.length,
    },
    coreFields,
    diffCoreFields,
  };
}

function isCoreFieldFinding(finding: BatchFinding): boolean {
  if (finding.section === '核心保单字段') return true;
  if (
    finding.positionJson &&
    typeof finding.positionJson === 'object' &&
    finding.positionJson.source === 'core_field_check'
  ) {
    return true;
  }
  return false;
}

const INCOMPLETE_FINDING_RE = /(ocr|cmap|parse|garbled|uninspected|incomplete|indeterminate|乱码|解析失败|未检|未覆盖|无法判定)/i;
const HIGH_RISK_OBJECT_RE = /(signature|digital_signature|pkcs|sm2|cert|stamp|seal|qr|barcode|电子签名|数字签名|签章|印章|公章|二维码)/i;

/**
 * Fallback client-side unified report builder when backend /report
 * endpoint is unavailable on an older server deployment.
 * Evaluates BOTH core and non-core findings with strict ADR-03 precedence.
 */
export function buildFallbackBatchReport(
  job: BatchJob,
  items: BatchJobItem[],
  findings: BatchFinding[],
  focusFields: string[] = []
): BatchJobReport {
  const allFindingsByItem = new Map<string, BatchFinding[]>();
  const coreFindingsByItem = new Map<string, BatchFinding[]>();
  for (const f of findings) {
    const allList = allFindingsByItem.get(f.itemId) || [];
    allList.push(f);
    allFindingsByItem.set(f.itemId, allList);
    if (isCoreFieldFinding(f)) {
      const coreList = coreFindingsByItem.get(f.itemId) || [];
      coreList.push(f);
      coreFindingsByItem.set(f.itemId, coreList);
    }
  }

  const policies: BatchReportPolicyItem[] = [];
  let consistentPolicies = 0;
  let inconsistentPolicies = 0;
  let passPolicies = 0;
  let failPolicies = 0;
  let incompletePolicies = 0;
  let reviewRequiredPolicies = 0;
  let p1AlertPolicies = 0;
  let p2AlertPolicies = 0;
  let failedPolicies = 0;
  let interruptedPolicies = 0;
  let skippedPolicies = 0;
  let pendingPolicies = 0;
  let totalCoreChecked = 0;
  let totalCoreExempted = 0;
  let totalCoreDiff = 0;

  for (const item of items) {
    const execStatus = item.status || 'PENDING';
    if (execStatus === 'SUCCESS') {
      const itemAllFindings = allFindingsByItem.get(item.id) || [];
      const itemCoreFindings = coreFindingsByItem.get(item.id) || [];
      const coreFields: BatchReportCoreField[] = [];
      const diffCoreFields: BatchReportCoreField[] = [];
      let exempted = 0;

      for (const f of itemCoreFindings) {
        const isExempted = (f.status || 'open') === 'exempted';
        if (isExempted) exempted += 1;
        const rawStatus =
          f.positionJson && typeof f.positionJson === 'object' && typeof f.positionJson.status === 'string'
            ? f.positionJson.status
            : '';
        const entry: BatchReportCoreField = {
          fieldKey: f.fieldKey || '',
          fieldLabel: f.fieldLabel || f.fieldKey || '',
          oldValue: f.oldValue || '',
          newValue: f.newValue || '',
          consistent: isExempted,
          status: isExempted ? 'EXEMPTED' : 'DIFF',
          rawStatus,
          exempted: isExempted,
          oldPage: f.oldPage ?? null,
          newPage: f.newPage ?? null,
          note: f.basis || '',
        };
        coreFields.push(entry);
        if (!isExempted) {
          diffCoreFields.push(entry);
        }
      }

      const coreFieldVerdict: CanonicalFinalVerdict =
        diffCoreFields.length > 0 ? 'FAIL' : 'PASS';

      let hasDocFail = false;
      let hasDocIncomplete = false;
      let hasDocReview = false;
      for (const f of itemAllFindings) {
        if ((f.status || 'open') === 'exempted') continue;
        const sev = String(f.severity || '').toLowerCase();
        const blob = `${f.section || ''} ${f.fieldKey || ''} ${f.fieldLabel || ''} ${f.basis || ''}`;
        if (INCOMPLETE_FINDING_RE.test(blob)) {
          hasDocIncomplete = true;
        } else if (sev === 'blocker' || sev === 'high' || sev === 'critical' || HIGH_RISK_OBJECT_RE.test(blob)) {
          hasDocFail = true;
        } else if (sev === 'major' || sev === 'medium' || sev === 'warning') {
          hasDocReview = true;
        }
      }
      if (item.outcome) {
        const outNorm = normalizeFinalVerdict(item.outcome);
        if (outNorm === 'FAIL') hasDocFail = true;
        else if (outNorm === 'INCOMPLETE') hasDocIncomplete = true;
        else if (outNorm === 'REVIEW_REQUIRED') hasDocReview = true;
      } else if (itemAllFindings.length === 0) {
        // Fail-Closed: frontend fallback never fabricates PASS when backend outcome is absent.
        hasDocIncomplete = true;
      }

      const documentVerdict: CanonicalFinalVerdict = hasDocFail
        ? 'FAIL'
        : hasDocIncomplete
          ? 'INCOMPLETE'
          : hasDocReview
            ? 'REVIEW_REQUIRED'
            : 'PASS';

      const finalVerdict = combineFinalVerdicts(coreFieldVerdict, documentVerdict);
      const alertLevel = alertLevelForFinalVerdict(finalVerdict);
      const consistent = finalVerdict === 'PASS';
      if (consistent) {
        consistentPolicies += 1;
        passPolicies += 1;
      } else if (finalVerdict === 'FAIL') {
        failPolicies += 1;
        inconsistentPolicies += 1;
      } else if (finalVerdict === 'INCOMPLETE') {
        incompletePolicies += 1;
      } else if (finalVerdict === 'REVIEW_REQUIRED') {
        reviewRequiredPolicies += 1;
      }
      if (alertLevel === 'P1') p1AlertPolicies += 1;
      else if (alertLevel === 'P2') p2AlertPolicies += 1;

      totalCoreChecked += coreFields.length;
      totalCoreExempted += exempted;
      totalCoreDiff += diffCoreFields.length;

      policies.push({
        policyNo: item.policyNo,
        itemId: item.id,
        verificationRecordId: item.verificationRecordId ?? null,
        contractName: item.contractName || '',
        executionStatus: execStatus,
        coreFieldVerdict,
        documentVerdict,
        finalVerdict,
        finalVerdictLabel: FINAL_VERDICT_LABELS[finalVerdict],
        alertLevel,
        consistent,
        verdict:
          finalVerdict === 'PASS'
            ? 'CONSISTENT'
            : finalVerdict === 'FAIL'
              ? 'INCONSISTENT'
              : finalVerdict,
        verdictLabel: FINAL_VERDICT_LABELS[finalVerdict],
        coreFieldSummary: {
          total: coreFields.length,
          matched: 0,
          exempted,
          diff: diffCoreFields.length,
        },
        coreFields,
        diffCoreFields,
        oldPdfName: item.oldPdfName || '',
        newPdfName: item.newPdfName || '',
        oldPageCount: item.oldPageCount ?? 0,
        newPageCount: item.newPageCount ?? 0,
        durationMs: item.durationMs ?? 0,
        pairingState: item.pairingState || 'PAIRED',
        skipReason: item.skipReason || '',
        errorMessage: item.errorMessage || '',
      });
    } else {
      let consistentVal: boolean | null = null;
      let nonSuccessFv: CanonicalFinalVerdict | null = null;
      let nonSuccessAl: CanonicalAlertLevel = 'NONE';
      if (execStatus === 'FAILED') {
        failedPolicies += 1;
        consistentVal = false;
        nonSuccessFv = 'INCOMPLETE';
        nonSuccessAl = 'P1';
      } else if (execStatus === 'INTERRUPTED') {
        interruptedPolicies += 1;
        consistentVal = false;
        nonSuccessFv = 'INCOMPLETE';
        nonSuccessAl = 'P1';
      } else if (execStatus === 'SKIPPED') {
        skippedPolicies += 1;
      } else {
        pendingPolicies += 1;
      }

      policies.push({
        policyNo: item.policyNo,
        itemId: item.id,
        verificationRecordId: item.verificationRecordId ?? null,
        contractName: item.contractName || '',
        executionStatus: execStatus,
        coreFieldVerdict: nonSuccessFv,
        documentVerdict: nonSuccessFv,
        finalVerdict: nonSuccessFv,
        finalVerdictLabel: nonSuccessFv
          ? FINAL_VERDICT_LABELS[nonSuccessFv]
          : EXECUTION_VERDICT_LABELS[execStatus] || execStatus,
        alertLevel: nonSuccessAl,
        consistent: consistentVal,
        verdict: execStatus,
        verdictLabel: EXECUTION_VERDICT_LABELS[execStatus] || execStatus,
        coreFieldSummary: {
          total: 0,
          matched: 0,
          exempted: 0,
          diff: 0,
        },
        coreFields: [],
        diffCoreFields: [],
        oldPdfName: item.oldPdfName || '',
        newPdfName: item.newPdfName || '',
        oldPageCount: item.oldPageCount ?? 0,
        newPageCount: item.newPageCount ?? 0,
        durationMs: item.durationMs ?? 0,
        pairingState: item.pairingState || 'PAIRED',
        skipReason: item.skipReason || '',
        errorMessage: item.errorMessage || '',
      });
    }
  }

  const nonPassPolicies = failPolicies + incompletePolicies + reviewRequiredPolicies;
  const comparedPolicies = passPolicies + nonPassPolicies;
  const consistencyRate =
    comparedPolicies > 0 ? Math.round((consistentPolicies / comparedPolicies) * 10000) / 100 : 0;

  return {
    reportVersion: BATCH_REPORT_VERSION,
    reportScope: BATCH_REPORT_SCOPE,
    scopeRule: BATCH_REPORT_SCOPE_RULE,
    generatedAt: new Date().toISOString(),
    job: {
      id: job.id,
      name: job.name || job.id,
      status: job.status,
      trigger: job.trigger,
      source: job.source || '',
      actor: job.actor || '',
      createdAt: job.createdAt || null,
      startedAt: job.startedAt || null,
      finishedAt: job.finishedAt || null,
      durationMs: job.durationMs ?? 0,
      rulesVersion: job.rulesVersion || '',
      execVersion: job.execVersion || '1.0.0',
      s3Prefix: job.s3Prefix || '',
    },
    focusFields,
    summary: {
      totalPolicies: items.length,
      comparedPolicies,
      consistentPolicies,
      inconsistentPolicies,
      nonPassPolicies,
      passPolicies,
      failPolicies,
      incompletePolicies,
      reviewRequiredPolicies,
      p1AlertPolicies,
      p2AlertPolicies,
      failedPolicies,
      interruptedPolicies,
      skippedPolicies,
      pendingPolicies,
      consistencyRate,
      totalCoreFieldsChecked: totalCoreChecked,
      matchedCoreFields: 0,
      exemptedCoreFields: totalCoreExempted,
      diffCoreFields: totalCoreDiff,
    },
    policies,
  };
}

export function filterBatchReportPolicies(
  report: BatchJobReport,
  mode: BatchReportFilterMode
): BatchJobReport {
  if (mode === 'all') return report;
  const filtered = report.policies.filter((p) => {
    const fv = resolvePolicyFinalVerdict(p);
    if (!fv) return false;
    return mode === 'inconsistent' ? fv !== 'PASS' : fv === 'PASS';
  });
  return {
    ...report,
    policies: filtered,
  };
}

export function formatBatchReportJson(report: BatchJobReport): string {
  return JSON.stringify(report, null, 2);
}

export const BATCH_REPORT_REDACTION_NOTICE =
  '脱敏版报告：不展示任何保单字段具体数值与原文内容，仅展示核心字段是否一致的结论及每个差异页的差异说明';

const CHECK_STATUS_LABELS_ZH: Record<string, string> = {
  MATCH: '一致',
  OLD_MATCH_XML_ONLY: '基准一致',
  NEW_MATCH_XML_ONLY: '目标一致',
  XML_ONLY: '一致',
  BOTH_DIFF: '双端差异',
  OLD_PLATFORM_DIFF: '基准差异',
  NEW_PLATFORM_ERR: '目标异常',
  NEW_PLATFORM_DIFF: '目标差异',
  DIFF: '不一致',
  MISSING: '缺失',
  EXEMPTED: '已豁免',
};

function formatRedactedPageLabel(oldPage: number | null, newPage: number | null): string {
  if (oldPage != null && newPage != null) {
    return oldPage === newPage ? `第 ${oldPage} 页` : `基准第 ${oldPage} 页 / 目标第 ${newPage} 页`;
  }
  if (oldPage != null) return `基准第 ${oldPage} 页`;
  if (newPage != null) return `目标第 ${newPage} 页`;
  return '未定位页码';
}

function redactCoreFieldEntry(cf: BatchReportCoreField): BatchReportCoreField {
  const rawSt = String(cf.rawStatus || cf.status || '').toUpperCase();
  const statusLabel = cf.exempted
    ? '已豁免'
    : CHECK_STATUS_LABELS_ZH[rawSt] ||
      CHECK_STATUS_LABELS_ZH[String(cf.status || '').toUpperCase()] ||
      (cf.consistent ? '一致' : '不一致');
  return {
    fieldKey: cf.fieldKey,
    fieldLabel: cf.fieldLabel,
    consistent: cf.consistent,
    status: cf.status,
    statusLabel,
    rawStatus: cf.rawStatus,
    exempted: cf.exempted,
    oldPage: cf.oldPage ?? null,
    newPage: cf.newPage ?? null,
    note: cf.exempted ? '已豁免' : '',
  };
}

function buildClientPageDiffSummaries(policy: BatchReportPolicyItem): BatchReportPageDiffSummary[] {
  if (Array.isArray(policy.pageDiffSummaries)) {
    return policy.pageDiffSummaries;
  }
  const buckets = new Map<
    string,
    {
      oldPage: number | null;
      newPage: number | null;
      diffCount: number;
      highRiskCount: number;
      fields: string[];
    }
  >();
  for (const cf of policy.diffCoreFields || []) {
    if (cf.exempted) continue;
    const op = cf.oldPage ?? null;
    const np = cf.newPage ?? null;
    const key = `${op ?? 'x'}:${np ?? 'x'}`;
    const existing = buckets.get(key) || {
      oldPage: op,
      newPage: np,
      diffCount: 0,
      highRiskCount: 0,
      fields: [],
    };
    existing.diffCount += 1;
    if (String(cf.rawStatus || '').toUpperCase() !== 'OLD_PLATFORM_DIFF') {
      existing.highRiskCount += 1;
    }
    const label = cf.fieldLabel || cf.fieldKey;
    if (label && !existing.fields.includes(label)) {
      existing.fields.push(label);
    }
    buckets.set(key, existing);
  }
  return Array.from(buckets.values())
    .sort((a, b) => (a.oldPage ?? a.newPage ?? 999999) - (b.oldPage ?? b.newPage ?? 999999))
    .map((b) => {
      const pageLabel = formatRedactedPageLabel(b.oldPage, b.newPage);
      const highText = b.highRiskCount > 0 ? `（含高风险 ${b.highRiskCount} 处）` : '';
      const fieldText = b.fields.length > 0 ? `；涉及字段：${b.fields.slice(0, 5).join('、')}` : '';
      return {
        pageLabel,
        oldPage: b.oldPage,
        newPage: b.newPage,
        diffCount: b.diffCount,
        highRiskCount: b.highRiskCount,
        categories: ['核心字段差异'],
        affectedFields: b.fields,
        description: `共 ${b.diffCount} 处差异${highText}：核心字段差异 ${b.diffCount} 处${fieldText}`,
      };
    });
}

export function redactBatchReport(report: BatchJobReport): BatchJobReport {
  return {
    ...report,
    reportMode: 'redacted' as BatchReportMode,
    redacted: true,
    redactionNotice: report.redactionNotice || BATCH_REPORT_REDACTION_NOTICE,
    scopeRule: BATCH_REPORT_REDACTION_NOTICE,
    policies: report.policies.map((pol) => {
      const coreFields = (pol.coreFields || []).map(redactCoreFieldEntry);
      const diffCoreFields = (pol.diffCoreFields || []).map(redactCoreFieldEntry);
      const pageDiffSummaries = buildClientPageDiffSummaries(pol);
      const reasons: string[] = [];
      if (diffCoreFields.length > 0) {
        const labels = diffCoreFields
          .map((d) => d.fieldLabel || d.fieldKey)
          .filter(Boolean)
          .slice(0, 5);
        if (labels.length > 0) {
          reasons.push(`核心字段不一致：${labels.join('、')}（具体数值已脱敏）`);
        }
      }
      if (pageDiffSummaries.length > 0) {
        const totalDiffs = pageDiffSummaries.reduce((acc, p) => acc + p.diffCount, 0);
        reasons.push(`共 ${pageDiffSummaries.length} 个差异页，累计 ${totalDiffs} 处差异`);
      }
      return {
        ...pol,
        coreFields,
        diffCoreFields,
        verdictReasons: reasons,
        diffPageCount: pageDiffSummaries.length,
        pageDiffSummaries,
      };
    }),
  };
}

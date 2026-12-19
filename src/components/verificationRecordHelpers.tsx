import React from 'react';
import { CheckCircle2, Clock, XCircle } from 'lucide-react';
import {
  RecordSeverityTier,
  ThreeWayStatus,
  VerificationMode,
  VerificationRecord,
  VerificationVerdict,
  VerifyEngineSource,
} from '../types/contract';
import { DOCUMENT_TYPE_LABELS } from '../utils/pdfCompareHelpers';
import { recordExportAuditEvent } from '../utils/api';

export function briefPdfName(fileName: string | undefined, pageCount: number | undefined): string {
  if (!fileName) return '—';
  const pages = typeof pageCount === 'number' && pageCount > 0 ? ` · ${pageCount}P` : '';
  if (fileName.length <= 32) return `${fileName}${pages}`;
  return `${fileName.slice(0, 16)}…${fileName.slice(-10)}${pages}`;
}

const CORE_BLOCKER_KEYS = new Set([
  'ContNo',
  'AppntName',
  'AppntIDNo',
  'InsuredName',
  'InsuredIDNo',
  'Amnt',
]);

export function classifyRecordSeverityTier(rec: VerificationRecord): RecordSeverityTier {
  if (rec.verdict === 'PASS') return 'PASS';
  const nonBlock = new Set([
    'MATCH',
    'OLD_MATCH_XML_ONLY',
    'NEW_MATCH_XML_ONLY',
    'XML_ONLY',
  ]);
  let fbBlocker = 0;
  let fbMajor = 0;
  let fbMinor = 0;
  for (const chk of rec.checksSnapshot || []) {
    if (chk.exempted || nonBlock.has(chk.status)) continue;
    if (CORE_BLOCKER_KEYS.has(chk.fieldKey)) fbBlocker += 1;
    else fbMajor += 1;
  }
  for (const diff of rec.compareDiffsSnapshot || []) {
    if (diff.exempted) continue;
    const risk = String(diff.risk || 'low').toLowerCase();
    if (risk === 'high' || (diff.fieldKey && CORE_BLOCKER_KEYS.has(diff.fieldKey))) {
      fbBlocker += 1;
    } else if (risk === 'medium') {
      fbMajor += 1;
    } else {
      fbMinor += 1;
    }
  }
  const blocker = Math.max(rec.stats?.blockerCount ?? 0, fbBlocker);
  const major = Math.max(rec.stats?.majorCount ?? 0, fbMajor);
  const minor = Math.max(rec.stats?.minorCount ?? 0, fbMinor);
  if (blocker > 0 || (major === 0 && minor === 0 && rec.verdict === 'FAIL')) {
    return 'BLOCKER';
  }
  if (major > 0) return 'MAJOR';
  return 'MINOR';
}

export function resolveRecordEngine(rec: VerificationRecord): VerifyEngineSource {
  if (rec.verifyEngine) return rec.verifyEngine;
  if ((rec.visionModelsUsed || []).includes('AI 基座终验')) return 'ai_final';
  return 'rule_fallback';
}

export function getModeLabel(mode: VerificationMode): {
  label: string;
  className: string;
} {
  switch (mode) {
    case 'THREE_WAY_REAL':
      return {
        label: '双版本对比',
        className: 'bg-brand-100 text-brand-800 border-brand-200',
      };
    case 'OLD_PDF_ONLY':
      return {
        label: '仅基准文档',
        className: 'bg-brand-50 text-brand-800 border-brand-100',
      };
    case 'NEW_PDF_ONLY':
      return {
        label: '仅目标文档',
        className: 'bg-brand-50 text-brand-800 border-brand-100',
      };
    default:
      return {
        label: '演示基线核对',
        className: 'bg-surface-2 text-ink-700 border-border-subtle',
      };
  }
}

export function getVerdictBadge(verdict: VerificationVerdict) {
  if (verdict === 'PASS') {
    return (
      <span className="wb-badge wb-badge-success">
        <CheckCircle2 className="w-3.5 h-3.5" />
        校验通过
      </span>
    );
  }
  if (verdict === 'FAIL') {
    return (
      <span className="wb-badge wb-badge-danger">
        <XCircle className="w-3.5 h-3.5" />
        存在差异
      </span>
    );
  }
  return (
    <span className="wb-badge wb-badge-warning">
      <Clock className="w-3.5 h-3.5" />
      待复测
    </span>
  );
}

export function getSourceBadge(source?: string) {
  if (source === 'BATCH_S3') {
    return <span className="wb-badge">批量核验</span>;
  }
  return <span className="wb-badge">手工核验</span>;
}

export function getVerifyEngineBadge(engine?: VerifyEngineSource) {
  if (engine === 'ai_final') {
    return <span className="wb-badge wb-badge-brand">AI 终验</span>;
  }
  if (engine === 'local_ocr_preview') {
    return <span className="wb-badge wb-badge-warning">本地 OCR 预览</span>;
  }
  return <span className="wb-badge">规则降级终验</span>;
}

export function renderStatusLabel(
  status: ThreeWayStatus,
  oldVal?: string,
  newVal?: string
): {
  text: string;
  cls: string;
} {
  switch (status) {
    case 'MATCH':
      return { text: '双方一致', cls: 'bg-success-soft text-success' };
    case 'OLD_MATCH_XML_ONLY':
      return {
        text: '基准文档已提取 (待传目标文档)',
        cls: 'bg-brand-50 text-brand-800 border border-brand-100',
      };
    case 'NEW_MATCH_XML_ONLY':
      return {
        text: '目标文档已提取 (待传基准文档)',
        cls: 'bg-brand-50 text-brand-800 border border-brand-100',
      };
    case 'NEW_PLATFORM_ERR':
      return { text: '目标文档差异/异常', cls: 'bg-danger-soft text-danger' };
    case 'OLD_PLATFORM_DIFF':
      return { text: '格式/字典差异', cls: 'bg-warning-soft text-warning' };
    case 'BOTH_DIFF':
      if (!oldVal && !newVal) {
        return { text: '均未检出', cls: 'bg-warning-soft text-warning' };
      }
      return { text: '存在差异', cls: 'bg-danger-soft text-danger' };
    default:
      return { text: '存在差异', cls: 'bg-danger-soft text-danger' };
  }
}


export function exportRecordMarkdown(rec: VerificationRecord) {
  const modeInfo = getModeLabel(rec.mode);
  const engineText =
    rec.verifyEngine === 'ai_final'
      ? 'AI 终验'
      : rec.verifyEngine === 'local_ocr_preview'
        ? '本地 OCR 预览（仅本地 OCR 预览，不作为双版本一致结论）'
        : '规则降级终验';
  const docLabel = DOCUMENT_TYPE_LABELS[rec.documentType || 'generic_doc'] || rec.documentType || '通用文档';
  const displayKey = rec.documentKey || rec.policyNo || rec.id;
  const safeFileKey = displayKey.replace(/[\\/:*?"<>|]/g, '_');
  const lines = [
    `# 文档双版比对归档记录 (${rec.id})`,
    '',
    `- **验证时间**: ${new Date(rec.createdAt).toLocaleString('zh-CN')}`,
    `- **文档类型**: ${docLabel} | **文档标识**: ${displayKey}${rec.policyNo ? ` | **保单号**: ${rec.policyNo}` : ''}`,
    `- **比对模式**: ${modeInfo.label}`,
    `- **最终结论**: ${rec.verdict} | **终验引擎**: ${engineText} | **审核人**: ${rec.reviewer}`,
    `- **基准文档**: ${rec.oldPdfFileName || '(未上传)'} (${rec.oldPdfPageCount} 页)`,
    `- **目标文档**: ${rec.newPdfFileName || '(未上传)'} (${rec.newPdfPageCount} 页)`,
    `- **视觉大模型**: ${rec.visionModelsUsed.join(' / ') || '纯矢量解析 (未调用视觉OCR)'}`,
    `- **审核备注**: ${rec.notes || '无'}`,
    '',
    '## 核心字段快照',
    '| 字段名 | 基准文档值 | 目标文档值 | 比对结论 | 说明 |',
    '| --- | --- | --- | --- | --- |',
    ...rec.checksSnapshot.map(
      (c) =>
        `| ${c.fieldLabel} | ${c.oldPdfValue || '-'} | ${c.newPdfValue || '-'} | ${renderStatusLabel(c.status, c.oldPdfValue, c.newPdfValue).text} | ${c.note} |`
    ),
  ];

  const blob = new Blob([lines.join('\n')], {
    type: 'text/markdown;charset=utf-8',
  });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = `验证记录_${safeFileKey}_${rec.id}.md`;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
  recordExportAuditEvent({
    count: 1,
    policyNos: [displayKey],
    format: 'markdown',
  });
}

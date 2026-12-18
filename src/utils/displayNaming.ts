/**
 * IntelliDiff 前端统一业务术语与展示名称规范（Single Source of Truth）
 *
 * 设计原则：
 * 1. 展示名称与系统内部 ID / 技术枚举解耦，绝不向业务用户直接暴露 QINGCLOUD_LOCAL、BATCH_S3、EDOR_URL 等内部标识。
 * 2. 兼容所有历史任务记录（如「合同比对 QINGCLOUD_LOCAL 2026-12-18 [00:00, 10:00)」）在展示层无损规范化，不改动数据库存量。
 * 3. 与后端 backend/app/services/batch_naming.py 保持 1:1 规则一致。
 */

export const BATCH_SOURCE_LABELS: Record<string, string> = {
  QINGCLOUD_LOCAL: '对象存储 + 本地打印商',
  QINGCLOUD_ORACLE: '对象存储 + Oracle',
  QINGCLOUD_MYSQL: '对象存储 + MySQL',
  LEGACY_S3_LOCAL: '对象存储 + 本地目录',
  QINGCLOUD: '对象存储 + 本地目录',
};

export const BATCH_TRIGGER_LABELS: Record<string, string> = {
  MANUAL: '手动触发',
  SCHEDULE: '定时调度',
  SCHEDULED: '定时调度',
  RESUME: '断点续跑',
};

export const BATCH_ACTOR_LABELS: Record<string, string> = {
  scheduler: '系统定时任务',
  manual: '手动发起',
};

export const BATCH_STATUS_LABELS: Record<string, string> = {
  PENDING: '排队中',
  QUEUED: '排队中',
  RUNNING: '执行中',
  COMPLETED: '已完成',
  SUCCEEDED: '已完成',
  COMPLETED_WITH_ERRORS: '完成（含异常）',
  FAILED: '执行失败',
  CANCELLING: '取消中',
  CANCELLED: '已取消',
  INTERRUPTED: '已中断',
  SUCCESS: '成功',
  PARTIAL: '部分成功',
  SKIPPED: '已跳过',
};

export const VERIFICATION_SOURCE_LABELS: Record<string, string> = {
  MANUAL: '手工核验',
  BATCH_S3: '批量核验',
};

export const VERDICT_LABELS: Record<string, string> = {
  PASS: '一致',
  CONSISTENT: '一致',
  MATCH: '一致',
  FAIL: '不一致',
  HAS_DIFFERENCES: '不一致',
  REVIEW_REQUIRED: '需复核',
  NEEDS_REVIEW: '需复核',
  PENDING_RETEST: '待复测',
  INCOMPLETE: '覆盖不全',
  INDETERMINATE: '无法判定',
  ERROR: '执行异常',
};

export const VERIFY_ENGINE_LABELS: Record<string, string> = {
  ai_final: 'AI 终验',
  ai_base: 'AI 基座终验',
  rule_fallback: '规则降级终验',
  local_ocr_preview: '本地 OCR 预览',
  manual: '人工核验',
};

export const EVENT_LEVEL_LABELS: Record<string, string> = {
  info: '信息',
  warning: '警告',
  error: '异常',
};

export const FORMAT_FAMILY_LABELS: Record<string, string> = {
  pdf: 'PDF 文档',
  image: '图片',
  text: '纯文本',
  structured_data: '结构化数据',
  markdown: 'Markdown',
  code: '代码',
};

export const SKIP_REASON_LABELS: Record<string, string> = {
  MISSING_NEW: '缺少目标文档',
  MISSING_OLD: '缺少基准文档',
  VENDOR_PDF_NOT_FOUND: '本地打印商目录未找到文档',
  ORACLE_NOT_FOUND: 'Oracle 未匹配到记录',
  EMPTY_EDOR_URL: '目标文档链接为空',
  PUB_EMAIL_NOT_FOUND: 'MySQL 未匹配到记录',
  PUB_EMAIL_EMPTY_URL: 'MySQL 目标文档链接为空',
  UNREADABLE_NAME: '文件名无法识别',
  CANCELLED: '任务已取消',
};

const JOB_TYPE_SCENE_PREFIX: Record<string, [string, string]> = {
  CONTRACT_COMPARE: ['保单批量核验', '保单定时核验'],
  PRODUCT_MANUAL_COMPARE: ['产品说明书批量核验', '产品说明书定时核验'],
  DOCUMENT_COMPARE: ['文档批量比对', '文档定时比对'],
};

const LEGACY_JOB_NAME_RE =
  /^(?:合同比对|合同对比)\s+(QINGCLOUD_LOCAL|QINGCLOUD_ORACLE|QINGCLOUD_MYSQL|LEGACY_S3_LOCAL|QINGCLOUD)\s+(.+)$/;

const WINDOW_LABEL_RE =
  /^(\d{4}-\d{2}-\d{2})\s*\[\s*(\d{2}:\d{2})\s*,\s*(\d{2}:\d{2})\s*\)$/;

function compactDate(dateStr: string): string {
  const s = dateStr.trim();
  if (s.length === 10 && s[4] === '-' && s[7] === '-') {
    return s.slice(5);
  }
  return s;
}

function formatWindowSuffix(dateStr: string, startTime: string, endTime: string): string {
  const md = compactDate(dateStr);
  const st = startTime.trim();
  const et = endTime.trim();
  if (!md) return '';
  if ((!st && !et) || (st === '00:00' && et === '24:00')) {
    return md;
  }
  if (st && et) return `${md} ${st}–${et}`;
  if (st) return `${md} ${st}起`;
  return md;
}

export function formatBatchJobDisplayName(
  rawName: string | null | undefined,
  options?: {
    trigger?: string | null;
    jobType?: string | null;
    fallbackId?: string;
  }
): string {
  const text = String(rawName || '').trim();
  if (!text) {
    return options?.fallbackId || '未命名批量任务';
  }

  const m = LEGACY_JOB_NAME_RE.exec(text);
  if (!m) {
    return text;
  }

  const jt = String(options?.jobType || 'CONTRACT_COMPARE').trim().toUpperCase();
  const trig = String(options?.trigger || 'MANUAL').trim().toUpperCase();
  const [manualLabel, schedLabel] = JOB_TYPE_SCENE_PREFIX[jt] || ['批量核验', '定时核验'];
  const prefix = trig === 'SCHEDULE' || trig === 'SCHEDULED' ? schedLabel : manualLabel;

  const rest = m[2].trim();
  const wm = WINDOW_LABEL_RE.exec(rest);
  if (wm) {
    const suffix = formatWindowSuffix(wm[1], wm[2], wm[3]);
    return suffix ? `${prefix} · ${suffix}` : prefix;
  }
  return rest ? `${prefix} · ${rest}` : prefix;
}

export function formatBatchSourceLabel(source: string | null | undefined): string {
  const key = String(source || '').trim().toUpperCase();
  if (!key) return '—';
  return BATCH_SOURCE_LABELS[key] || key;
}

export function formatBatchTriggerLabel(trigger: string | null | undefined): string {
  const key = String(trigger || '').trim().toUpperCase();
  if (!key) return '—';
  return BATCH_TRIGGER_LABELS[key] || key;
}

export function formatBatchActorLabel(actor: string | null | undefined): string {
  const raw = String(actor || '').trim();
  if (!raw) return '—';
  return BATCH_ACTOR_LABELS[raw.toLowerCase()] || raw;
}

export function formatBatchStatusLabel(status: string | null | undefined): string {
  const key = String(status || '').trim().toUpperCase();
  if (!key) return '—';
  return BATCH_STATUS_LABELS[key] || status || '—';
}

export function formatVerificationSourceLabel(source: string | null | undefined): string {
  const key = String(source || '').trim().toUpperCase();
  if (!key) return '手工核验';
  return VERIFICATION_SOURCE_LABELS[key] || key;
}

export function formatVerdictLabel(verdict: string | null | undefined): string {
  const key = String(verdict || '').trim().toUpperCase();
  if (!key) return '—';
  return VERDICT_LABELS[key] || verdict || '—';
}

export function formatVerifyEngineLabel(engine: string | null | undefined): string {
  const key = String(engine || '').trim();
  if (!key) return '—';
  return VERIFY_ENGINE_LABELS[key] || key;
}

export function formatFormatFamilyLabel(family: string | null | undefined): string {
  const key = String(family || '').trim().toLowerCase();
  if (!key) return '—';
  return FORMAT_FAMILY_LABELS[key] || family || '—';
}

export const JOB_TYPE_LABELS: Record<string, string> = {
  CONTRACT_COMPARE: '保单核验',
  PRODUCT_MANUAL_COMPARE: '产品说明书核验',
  DOCUMENT_COMPARE: '文档比对',
};

export function formatJobTypeLabel(jobType: string | null | undefined): string {
  const key = String(jobType || 'CONTRACT_COMPARE').trim().toUpperCase();
  return JOB_TYPE_LABELS[key] || key;
}

export function formatSkipReasonLabel(reason: string | null | undefined): string {
  const key = String(reason || '').trim().toUpperCase();
  if (!key) return '—';
  return SKIP_REASON_LABELS[key] || reason || '—';
}

export function formatEventLevelLabel(level: string | null | undefined): string {
  const key = String(level || '').trim().toLowerCase();
  if (!key) return '信息';
  return EVENT_LEVEL_LABELS[key] || level || '信息';
}

/**
 * Layer batch execution event messages into a business-readable summary while
 * preserving the untouched raw technical message for expandable ops diagnostics.
 */
export function formatBatchEventDisplay(rawMessage: string | null | undefined): {
  summary: string;
  raw: string;
  hasTechnicalDiff: boolean;
} {
  const raw = String(rawMessage || '').trim();
  if (!raw) {
    return { summary: '—', raw: '', hasTechnicalDiff: false };
  }
  const summary = raw
    .replace(/\bQINGCLOUD_LOCAL\b/g, '对象存储 + 本地打印商')
    .replace(/\bQINGCLOUD_ORACLE\b/g, '对象存储 + Oracle')
    .replace(/\bQINGCLOUD_MYSQL\b/g, '对象存储 + MySQL')
    .replace(/\bLEGACY_S3_LOCAL\b/g, '对象存储 + 本地目录')
    .replace(/\bPUB_EMAIL_SEND\b/gi, '邮件投递表')
    .replace(/\bEDOR_URL\b/g, '目标文档链接')
    .replace(/青云旧件/g, '对象存储基准文档');
  return {
    summary,
    raw,
    hasTechnicalDiff: summary !== raw,
  };
}

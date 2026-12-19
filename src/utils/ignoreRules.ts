import { IgnoreRule, ThreeWayFieldCheck } from '../types/contract';
import { PdfBBoxPct, PdfCompareDiff } from '../types/pdfCompare';

export interface RuleMatchContext {
  policyNo?: string;
  productName?: string;
  oldFileName?: string;
  newFileName?: string;
}

export const MIN_BOUNDED_PATTERN_LEN = 4;

/** 与后端 ignore_rules.py 保持 1:1 一致的高风险受保护字段键集合 */
export const PROTECTED_HIGH_RISK_FIELD_KEYS: ReadonlySet<string> = new Set([
  'contno',
  'policyno',
  'policy_no',
  'appntidno',
  'insuredidno',
  'amnt',
  'suminsured',
  'sum_insured',
  'shiftpremandprem',
  'totalpremium',
  'total_premium',
  'prem',
  'cvalidate',
  'effectivedate',
  'effective_date',
  'payyears',
  'years',
  'payintv',
  'appntbankaccno',
  'bnfnames',
  'riderschedule',
]);

export interface HardGuardCategoryInfo {
  id: string;
  label: string;
  detail: string;
}

/** 11 类 Fail-Closed 不可豁免红线说明（与 backend/app/services/ignore_rules.py 对齐） */
export const HARD_GUARD_CATEGORIES: HardGuardCategoryInfo[] = [
  { id: 'protected_field', label: '核心受保护字段', detail: '保单号、证件号、保额/保费、生效日、缴费期、银行账号、受益人等' },
  { id: 'amount', label: '金额与币种变更', detail: '含 ¥/元/万元/RMB/中文大写金额或金额类字段差异' },
  { id: 'date', label: '日期与效期变更', detail: '年月日格式、生效日/出生日/签发日/期满日等差异' },
  { id: 'ratio_rate', label: '比例、费率与折算', detail: '百分比、千分比、几成/几折、利率与赔付比例变化' },
  { id: 'numeric', label: '数字与表格数值', detail: '任意阿拉伯数字或中文大写/财务数字发生增删改' },
  { id: 'negation_polarity', label: '否定词与极性反转', detail: '如“承担/不承担”“免责/除外”“仅限/必须”语义极性变化' },
  { id: 'stamp', label: '印章与骑缝章', detail: '公章、签章、骑缝章等图形印鉴差异' },
  { id: 'signature', label: '电子签名与证书完整性', detail: '数字签名、PKCS/SM2 证书及签章完整性异常' },
  { id: 'qr_payload', label: '二维码与条码载荷', detail: 'QR 码、条形码内容或验真链接变化' },
  { id: 'uninspected', label: '未检区域与解析失败', detail: 'OCR 失败、CMap 乱码、解析报错或覆盖缺口' },
  { id: 'high_risk_missing', label: '高风险无文本证据项', detail: '高风险实质差异且双侧均缺失可核查文本证据' },
];

const NON_BLOCKING_STATUSES = new Set([
  'MATCH',
  'OLD_MATCH_XML_ONLY',
  'NEW_MATCH_XML_ONLY',
  'XML_ONLY',
]);

const DATE_RE =
  /(?:\d{4}\s*[-/.年]\s*\d{1,2}\s*[-/.月]\s*\d{1,2}\s*日?|\d{4}\s*年\s*\d{1,2}\s*月|\d{1,2}\s*月\s*\d{1,2}\s*日|[零〇一二三四五六七八九十壹贰叁肆伍陆柒捌玖拾]{2,4}\s*年\s*[零〇一二三四五六七八九十壹贰叁肆伍陆柒捌玖拾]{1,3}\s*月(?:\s*[零〇一二三四五六七八九十壹贰叁肆伍陆柒捌玖拾]{1,3}\s*日)?)/g;

const AMOUNT_RE =
  /(?:[¥￥$]\s*\d|\d[\d,]*(?:\.\d+)?\s*(?:万元|亿元|元|圆|rmb|cny|usd|hkd)|(?:人民币|RMB|CNY)\s*[零〇一二三四五六七八九十百千万亿两壹贰叁肆伍陆柒捌玖拾佰仟萬億\d,.]+|[零〇一二三四五六七八九十百千万亿两壹贰叁肆伍陆柒捌玖拾佰仟萬億]+\s*(?:万元|亿元|元整|元|圆整|圆))/i;

const AMOUNT_FIELD_RE =
  /(?:保额|保费|金额|现金价值|给付|赔付|免赔额|保单价值|amnt|prem|amount|fee|sum_insured)/i;

const DATE_FIELD_RE =
  /(?:日期|生效日|起期|止期|出生日|签发日|期满日|date|validate|birthday)/i;

const RATIO_RE =
  /(?:\d+(?:\.\d+)?\s*[%％‰]|(?:百分之|千分之|万分之|十分之)[\d.零〇一二三四五六七八九十百千万壹贰叁肆伍陆柒捌玖拾佰仟点]+|[一二三四五六七八九十壹贰叁肆伍陆柒捌玖拾](?:点[一二三四五六七八九])?[成折])/gi;

const RATIO_FIELD_RE =
  /(?:比例|费率|利率|折算|份额|比率|赔付比|rate|ratio|percent)/i;

const NEGATION_CN_TERMS = [
  '不承担', '不予', '不得', '不再', '并非', '绝不', '严禁', '免除', '除外', '免责',
  '免赔', '无权', '无效', '无需', '无须', '不必', '禁止', '不可', '不能', '不适用',
  '不负', '不赔', '不退', '拒绝', '终止', '解除', '丧失', '放弃', '仅承担', '仅赔付',
  '只赔付', '仅限', '必须', '应当', '不', '无', '非', '未', '免', '须', '仅', '只',
];

const NEGATION_EN_RE =
  /\b(?:not|no|never|without|exclude|excluded|exclusion|exempt|except|prohibit|forbid|must|shall|only|unless|void|invalid|waive|forfeit|terminate|cancel)\b/gi;

const STAMP_KEYWORDS = ['stamp', 'seal', '印章', '公章', '签章', '骑缝章'];
const SIGNATURE_KEYWORDS = [
  'signature', 'digital_signature', 'pkcs', 'sm2', 'cert', 'certificate',
  'integrity', '电子签名', '数字签名', '签章完整性',
];
const QR_KEYWORDS = ['qr', 'qrcode', 'barcode', '二维码', '条码'];
const UNINSPECTED_KEYWORDS = [
  'uninspected', 'coverage_gap', 'ocr_failed', 'ocr_error', 'parse_error',
  'parse_failed', 'cmap', 'garbled', 'uncovered', 'undecodable',
  '未检查', '未检区域', '未覆盖', '解析失败', '乱码',
];

const THOUSANDS_RE = /(?<=\d),(?=\d{3}(?:\D|$))/g;
const NUMBER_RE = /\d+(?:\.\d+)?/g;
const CN_NUMBER_RE =
  /[零〇一二三四五六七八九十百千万亿两壹贰叁肆伍陆柒捌玖拾佰仟萬億]+(?:点[零〇一二三四五六七八九壹贰叁肆伍陆柒捌玖]+)?/g;

const HIGH_RISK_SUBSTANTIVE_TYPES = new Set([
  'business_content', 'text', 'numeric', 'table_data', 'graphic', 'qr', 'pdf_object', 'page_structure',
]);

function normalizeToken(value: string | null | undefined): string {
  return String(value ?? '')
    .normalize('NFKC')
    .replace(/\s+/g, ' ')
    .trim()
    .toLowerCase();
}

function compactFieldKey(value: string | null | undefined): string {
  return normalizeToken(value).replace(/[\s_\-:：]+/g, '');
}

function escapeRegExp(str: string): string {
  return str.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

function extractNumbers(text: string): string[] {
  let norm = String(text || '').normalize('NFKC');
  let prev = '';
  while (prev !== norm) {
    prev = norm;
    norm = norm.replace(THOUSANDS_RE, '');
  }
  const matches = norm.match(NUMBER_RE) || [];
  return matches.map((n) => {
    if (n.includes('.')) {
      return n.replace(/0+$/, '').replace(/\.$/, '') || '0';
    }
    return n.replace(/^0+/, '') || '0';
  });
}

function extractCnNumbers(text: string): string[] {
  return String(text || '').normalize('NFKC').match(CN_NUMBER_RE) || [];
}

function arraysEqual(a: string[], b: string[]): boolean {
  if (a.length !== b.length) return false;
  return a.every((v, i) => v === b[i]);
}

function negationSignature(text: string): string {
  const norm = normalizeToken(text);
  if (!norm) return '';
  const counts: Record<string, number> = {};
  for (const term of NEGATION_CN_TERMS) {
    let idx = 0;
    let count = 0;
    while ((idx = norm.indexOf(term, idx)) !== -1) {
      count += 1;
      idx += term.length;
    }
    if (count > 0) counts[term] = count;
  }
  const enMatches = norm.match(NEGATION_EN_RE) || [];
  for (const m of enMatches) {
    const k = `en:${m.toLowerCase()}`;
    counts[k] = (counts[k] || 0) + 1;
  }
  return Object.keys(counts)
    .sort()
    .map((k) => `${k}:${counts[k]}`)
    .join('|');
}

export function isProtectedFieldKey(fieldKey: string): boolean {
  const compact = compactFieldKey(fieldKey);
  if (!compact) return false;
  return PROTECTED_HIGH_RISK_FIELD_KEYS.has(compact);
}

/** 前端前置校验字段级忽略规则关键字（与后端 _validate_field_rule_key 保持一致） */
export function validateFieldRuleKey(fieldKey: string): string | null {
  const trimmed = (fieldKey || '').trim();
  const norm = normalizeToken(trimmed);
  const compact = compactFieldKey(trimmed);
  if (!norm) {
    return '请填写字段标识或文本关键字';
  }
  if (
    PROTECTED_HIGH_RISK_FIELD_KEYS.has(compact) ||
    AMOUNT_FIELD_RE.test(trimmed) ||
    DATE_FIELD_RE.test(trimmed) ||
    RATIO_FIELD_RE.test(trimmed) ||
    [...STAMP_KEYWORDS, ...SIGNATURE_KEYWORDS, ...QR_KEYWORDS, ...UNINSPECTED_KEYWORDS].some((kw) =>
      norm.includes(kw)
    )
  ) {
    return `「${trimmed}」属于高风险受保护字段或类别，系统禁止配置白名单豁免`;
  }
  const isExactAsciiIdent = /^[A-Za-z][A-Za-z0-9_]{1,}$/.test(trimmed);
  if (compact.length < MIN_BOUNDED_PATTERN_LEN && !isExactAsciiIdent) {
    return `关键字长度不得少于 ${MIN_BOUNDED_PATTERN_LEN} 个字符（已废除 2 字符宽泛匹配），或须为精确英文字段标识`;
  }
  return null;
}

/** 前端前置校验坐标区域容差参数 */
export function validateRegionRuleInput(input: {
  page: string;
  x1: string;
  y1: string;
  x2: string;
  y2: string;
  tolerance: string;
}): string | null {
  const pageStr = (input.page || '').trim();
  if (pageStr !== '') {
    const p = Number(pageStr);
    if (!Number.isInteger(p) || p < 0 || p > 9999) {
      return '页码须为 0–9999 的整数（0 或留空表示全页）';
    }
  }
  const nums: Array<[string, number]> = [
    ['x1', Number(input.x1)],
    ['y1', Number(input.y1)],
    ['x2', Number(input.x2)],
    ['y2', Number(input.y2)],
    ['容差', Number(input.tolerance)],
  ];
  for (const [label, val] of nums) {
    if (!Number.isFinite(val) || val < 0 || val > 1) {
      return `${label} 须为 0.00 至 1.00 之间的数值`;
    }
  }
  const x1 = Number(input.x1);
  const y1 = Number(input.y1);
  const x2 = Number(input.x2);
  const y2 = Number(input.y2);
  if (x1 >= x2 || y1 >= y2) {
    return '坐标区域须满足 x1 < x2 且 y1 < y2';
  }
  return null;
}

export function describeTolerance(tolerance: number): string {
  if (!Number.isFinite(tolerance)) return '未设定';
  if (tolerance >= 0.999) return '区域内完全忽略';
  if (tolerance <= 0.001) return '零容差（仅忽略无视觉差异项）';
  if (tolerance <= 0.1) return '极轻微抗锯齿/渲染容差';
  if (tolerance <= 0.25) return '轻度版式/水印偏差容差';
  return `中等视觉偏差容差（允许 ${(tolerance * 100).toFixed(0)}% 差异）`;
}

/** 与后端 check_hard_guard_for_diff 对齐：返回非空字符串表示高风险不可豁免 */
export function checkHardGuardForDiff(diff: Partial<PdfCompareDiff>): string | null {
  if (!diff || typeof diff !== 'object') return null;
  const diffType = normalizeToken(diff.diffType);
  const ev = (diff.evidence && typeof diff.evidence === 'object' ? diff.evidence : {}) as Record<
    string,
    unknown
  >;
  const evKind = normalizeToken(typeof ev.kind === 'string' ? ev.kind : '');
  const fieldKey = String(diff.fieldKey || '');
  const fieldLabel = String(diff.fieldLabel || '');
  const oldText = String(diff.oldText || '');
  const newText = String(diff.newText || '');
  const combinedMeta = [diffType, evKind, normalizeToken(fieldKey), normalizeToken(fieldLabel)].join(
    ' '
  );
  const combinedAll = `${combinedMeta} ${normalizeToken(oldText)} ${normalizeToken(newText)}`;

  // 1. Uninspected / OCR / parse / garbled
  if (
    ['uninspected', 'coverage_gap', 'ocr_error', 'parse_error'].includes(diffType) ||
    Boolean(ev.ocrFailed) ||
    Boolean(ev.parseFailed) ||
    Boolean(ev.garbled) ||
    UNINSPECTED_KEYWORDS.some((kw) => combinedMeta.includes(kw))
  ) {
    return 'hard_guard:uninspected_region';
  }

  // 2. Electronic signature
  if (
    (diffType === 'pdf_object' && SIGNATURE_KEYWORDS.some((kw) => combinedAll.includes(kw))) ||
    SIGNATURE_KEYWORDS.some((kw) => evKind.includes(kw)) ||
    SIGNATURE_KEYWORDS.some((kw) =>
      `${normalizeToken(fieldKey)} ${normalizeToken(fieldLabel)}`.includes(kw)
    )
  ) {
    return 'hard_guard:electronic_signature';
  }

  // 3. QR / barcode
  if (diffType === 'qr' || QR_KEYWORDS.some((kw) => combinedMeta.includes(kw))) {
    return 'hard_guard:qr_payload';
  }

  // 4. Stamp / seal
  if (
    (diffType === 'graphic' && STAMP_KEYWORDS.some((kw) => combinedAll.includes(kw))) ||
    STAMP_KEYWORDS.some((kw) => evKind.includes(kw)) ||
    STAMP_KEYWORDS.some((kw) =>
      `${normalizeToken(fieldKey)} ${normalizeToken(fieldLabel)}`.includes(kw)
    )
  ) {
    return 'hard_guard:stamp';
  }

  // 5. Protected field key
  if (PROTECTED_HIGH_RISK_FIELD_KEYS.has(compactFieldKey(fieldKey))) {
    return `hard_guard:protected_field:${fieldKey}`;
  }

  // 6. Negation / polarity change
  if (negationSignature(oldText) !== negationSignature(newText)) {
    return 'hard_guard:negation_polarity';
  }

  // 7. Date change
  const oldDates = oldText.normalize('NFKC').match(DATE_RE) || [];
  const newDates = newText.normalize('NFKC').match(DATE_RE) || [];
  if ((oldDates.length > 0 || newDates.length > 0) && !arraysEqual(oldDates, newDates)) {
    return 'hard_guard:date';
  }
  if (
    DATE_FIELD_RE.test(`${fieldKey} ${fieldLabel}`) &&
    normalizeToken(oldText) !== normalizeToken(newText)
  ) {
    return 'hard_guard:date';
  }

  // 8. Amount change
  if (
    (AMOUNT_RE.test(oldText) ||
      AMOUNT_RE.test(newText) ||
      AMOUNT_FIELD_RE.test(`${fieldKey} ${fieldLabel}`)) &&
    normalizeToken(oldText) !== normalizeToken(newText)
  ) {
    return 'hard_guard:amount';
  }

  // 9. Ratio / rate change
  const oldRatios = oldText.normalize('NFKC').match(RATIO_RE) || [];
  const newRatios = newText.normalize('NFKC').match(RATIO_RE) || [];
  if ((oldRatios.length > 0 || newRatios.length > 0) && !arraysEqual(oldRatios, newRatios)) {
    return 'hard_guard:ratio_rate';
  }
  if (
    RATIO_FIELD_RE.test(`${fieldKey} ${fieldLabel}`) &&
    normalizeToken(oldText) !== normalizeToken(newText)
  ) {
    return 'hard_guard:ratio_rate';
  }

  // 10. Numeric change (Arabic + Chinese numerals)
  if (diffType === 'numeric') {
    return 'hard_guard:numeric';
  }
  if (!arraysEqual(extractNumbers(oldText), extractNumbers(newText))) {
    return 'hard_guard:numeric';
  }
  if (!arraysEqual(extractCnNumbers(oldText), extractCnNumbers(newText))) {
    return 'hard_guard:numeric_cn';
  }

  // 11. High-risk substantive diff with missing text evidence
  const risk = normalizeToken(diff.risk);
  if (
    risk === 'high' &&
    HIGH_RISK_SUBSTANTIVE_TYPES.has(diffType) &&
    !oldText.trim() &&
    !newText.trim() &&
    !Boolean(ev.informational)
  ) {
    return 'hard_guard:high_risk_missing_text_evidence';
  }

  return null;
}

export function checkHardGuardForCheck(check: ThreeWayFieldCheck): string | null {
  if (!check || NON_BLOCKING_STATUSES.has(check.status)) {
    return null;
  }
  if (PROTECTED_HIGH_RISK_FIELD_KEYS.has(compactFieldKey(check.fieldKey))) {
    return `hard_guard:protected_field:${check.fieldKey}`;
  }
  return checkHardGuardForDiff({
    diffType: 'business_content',
    fieldKey: check.fieldKey,
    fieldLabel: check.fieldLabel,
    oldText: check.oldPdfValue,
    newText: check.newPdfValue,
  });
}

function templateMatches(rule: IgnoreRule, ctx: RuleMatchContext): boolean {
  const prefix = (rule.templatePrefix || '').trim().toLowerCase();
  if (!prefix) return true;
  const haystacks = [
    ctx.policyNo || '',
    ctx.productName || '',
    ctx.oldFileName || '',
    ctx.newFileName || '',
  ].map((s) => s.trim().toLowerCase());
  return haystacks.some((h) => h && (h.startsWith(prefix) || h.includes(prefix)));
}

function boundedPatternMatches(normKey: string, normText: string): boolean {
  if (normKey.replace(/\s+/g, '').length < MIN_BOUNDED_PATTERN_LEN) {
    return false;
  }
  if (normText === normKey) return true;
  const re = new RegExp(
    `(?<![0-9A-Za-z_\\u4e00-\\u9fff])${escapeRegExp(normKey)}(?![0-9A-Za-z_\\u4e00-\\u9fff])`
  );
  return re.test(normText);
}

/**
 * 与后端 _field_rule_matches_text 保持一致：
 * 1. 精确规范化字段名匹配；或
 * 2. 紧凑长度 >= 4 的词边界锚定匹配（废除 2 字符宽泛子串匹配）。
 */
function fieldMatchesText(
  rule: IgnoreRule,
  candidates: string[],
  fieldNameCandidates?: string[]
): boolean {
  const normKey = normalizeToken(rule.fieldKey);
  const compactKey = compactFieldKey(rule.fieldKey);
  if (!normKey) return false;

  const nameList = fieldNameCandidates ?? candidates;
  for (const rawName of nameList) {
    const normName = normalizeToken(rawName);
    if (!normName) continue;
    if (normName === normKey || compactFieldKey(rawName) === compactKey) {
      return true;
    }
  }

  if (compactKey.length < MIN_BOUNDED_PATTERN_LEN) {
    return false;
  }
  for (const raw of candidates) {
    const normText = normalizeToken(raw);
    if (!normText) continue;
    if (boundedPatternMatches(normKey, normText)) {
      return true;
    }
  }
  return false;
}

function bboxPctToUnit(
  bbox?: PdfBBoxPct | null
): [number, number, number, number] | null {
  if (!bbox) return null;
  const x = Number(bbox.x);
  const y = Number(bbox.y);
  const w = Number(bbox.w);
  const h = Number(bbox.h);
  if (![x, y, w, h].every((v) => Number.isFinite(v))) return null;
  if (w <= 0 && h <= 0) return null;
  const rx1 = Math.max(0, Math.min(1, x / 100));
  const ry1 = Math.max(0, Math.min(1, y / 100));
  const rx2 = Math.max(rx1, Math.min(1, (x + Math.max(w, 0.2)) / 100));
  const ry2 = Math.max(ry1, Math.min(1, (y + Math.max(h, 0.2)) / 100));
  return [rx1, ry1, rx2, ry2];
}

function visualWithinTolerance(diff: PdfCompareDiff, tolerance: number): boolean {
  if (tolerance >= 1) return true;
  const evidence = diff.evidence || {};
  const hasVisualScore =
    diff.diffType === 'graphic' ||
    typeof evidence.ssimBefore === 'number' ||
    typeof evidence.ssimAfter === 'number';
  if (!hasVisualScore) return true;
  const scores: number[] = [];
  if (typeof evidence.ssimAfter === 'number') scores.push(evidence.ssimAfter);
  if (typeof evidence.ssimBefore === 'number') scores.push(evidence.ssimBefore);
  if (typeof evidence.ssim === 'number') scores.push(evidence.ssim);
  if (scores.length === 0) return true;
  const delta = Math.max(0, 1 - Math.max(...scores));
  return delta <= tolerance;
}

function regionMatchesDiff(rule: IgnoreRule, diff: PdfCompareDiff): boolean {
  if (
    rule.x1 == null ||
    rule.y1 == null ||
    rule.x2 == null ||
    rule.y2 == null
  ) {
    return false;
  }
  const tol = typeof rule.tolerance === 'number' ? rule.tolerance : 1;
  if (!visualWithinTolerance(diff, tol)) return false;

  const sides: Array<{ page: number | null; box: PdfBBoxPct | null }> = [
    { page: diff.oldPage, box: diff.oldBBox },
    { page: diff.newPage, box: diff.newBBox },
  ];
  for (const side of sides) {
    if (rule.page != null && rule.page > 0) {
      if (side.page == null || Number(side.page) !== Number(rule.page)) {
        continue;
      }
    }
    const unit = bboxPctToUnit(side.box);
    if (!unit) continue;
    const [bx1, by1, bx2, by2] = unit;
    const cx = (bx1 + bx2) / 2;
    const cy = (by1 + by2) / 2;
    const centerInside =
      rule.x1 <= cx && cx <= rule.x2 && rule.y1 <= cy && cy <= rule.y2;
    const ix1 = Math.max(rule.x1, bx1);
    const iy1 = Math.max(rule.y1, by1);
    const ix2 = Math.min(rule.x2, bx2);
    const iy2 = Math.min(rule.y2, by2);
    const interArea = Math.max(0, ix2 - ix1) * Math.max(0, iy2 - iy1);
    const boxArea = Math.max((bx2 - bx1) * (by2 - by1), 1e-9);
    if (centerInside || interArea / boxArea >= 0.5) {
      return true;
    }
  }
  return false;
}

export type AnnotatedPdfCompareDiff = PdfCompareDiff & {
  exempted?: boolean;
  exemptRuleId?: string;
  exemptRuleName?: string;
  exemptReason?: string;
};

export function applyIgnoreRulesClient(
  rules: IgnoreRule[],
  ctx: RuleMatchContext,
  checks: ThreeWayFieldCheck[],
  engineDiffs: PdfCompareDiff[]
): {
  checks: ThreeWayFieldCheck[];
  engineDiffs: AnnotatedPdfCompareDiff[];
  exemptedCount: number;
} {
  const applicable = rules.filter((r) => r.enabled && templateMatches(r, ctx));
  let exemptedCount = 0;

  const nextChecks = checks.map((chk) => {
    if (NON_BLOCKING_STATUSES.has(chk.status)) {
      return chk;
    }
    if (checkHardGuardForCheck(chk)) {
      return chk;
    }
    const matched = applicable.find((r) => {
      if (r.ruleType === 'field') {
        return fieldMatchesText(
          r,
          [chk.fieldKey, chk.fieldLabel, chk.oldPdfValue, chk.newPdfValue],
          [chk.fieldKey, chk.fieldLabel]
        );
      }
      if (r.ruleType === 'region' && (chk.oldBBox || chk.newBBox)) {
        return regionMatchesDiff(r, {
          id: chk.id,
          diffType: 'business_content',
          risk: 'medium',
          confidence: 1,
          needsReview: false,
          oldPage: chk.oldPage ?? chk.page,
          newPage: chk.newPage ?? chk.page,
          oldText: chk.oldPdfValue,
          newText: chk.newPdfValue,
          oldBBox: chk.oldBBox ?? null,
          newBBox: chk.newBBox ?? null,
          oldBBoxPdf: null,
          newBBoxPdf: null,
          method: 'check',
          evidence: {},
        });
      }
      return false;
    });
    if (!matched) return chk;
    exemptedCount += 1;
    return {
      ...chk,
      exempted: true,
      exemptRuleId: matched.id,
      exemptRuleName: matched.name,
      exemptReason: matched.reason || matched.name,
    };
  });

  const nextDiffs: AnnotatedPdfCompareDiff[] = engineDiffs.map((diff) => {
    if (checkHardGuardForDiff(diff)) {
      return diff;
    }
    const matched = applicable.find((r) => {
      if (r.ruleType === 'field') {
        const col =
          typeof diff.evidence?.column === 'string' ? diff.evidence.column : '';
        return fieldMatchesText(
          r,
          [diff.fieldKey ?? '', diff.fieldLabel ?? '', diff.oldText, diff.newText, col],
          [diff.fieldKey ?? '', diff.fieldLabel ?? '', col]
        );
      }
      if (r.ruleType === 'region') {
        return regionMatchesDiff(r, diff);
      }
      return false;
    });
    if (!matched) return diff;
    exemptedCount += 1;
    return {
      ...diff,
      exempted: true,
      exemptRuleId: matched.id,
      exemptRuleName: matched.name,
      exemptReason: matched.reason || matched.name,
    };
  });

  return { checks: nextChecks, engineDiffs: nextDiffs, exemptedCount };
}

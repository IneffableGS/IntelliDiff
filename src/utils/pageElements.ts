import type {
  DiffSeverity,
  PageComparableElements,
  PageComparisonSummary,
  PageElementDiffItem,
  PageKeyValueElement,
  PageTableElement,
  PageVisualElement,
  ParsedXmlDataset,
  PdfPageData,
  PdfTextItem,
  PlacedPdfImage,
  VisionPageRecognitionResult,
} from '../types/contract.ts';

const WINGDINGS_PUA_MAP: Record<string, string> = {
  '\uF0D8': '➢',
  '\uF0FC': '✓',
  '\uF0FE': '☑',
  '\uF0A8': '□',
  '\uF0B7': '•',
  '\uF0A7': '▪',
  '\uF076': '❖',
  '\uF06C': '●',
  '\uF071': '❑',
  '\uF075': '◆',
  '\uF0A1': '○',
  '\uF0D0': '▶',
  '\uF0B0': '°',
  '\uF0B1': '±',
  '\uF0D7': '×',
  '\uF0B8': '÷',
};

/**
 * Strips invalid PDF control/replacement characters, maps known Wingdings/Symbol
 * PUA bullets/checkboxes to standard Unicode, and repairs spaced-out grid-box
 * digits or vertical CJK headings.
 */
export function sanitizePdfText(raw: string): string {
  if (!raw) return '';
  let text = raw
    .replace(/[\uFFFC\uFFFD\uFFFE\uFFFF]+/g, '')
    .replace(/[\uE000-\uF8FF]/g, (ch) => WINGDINGS_PUA_MAP[ch] ?? '')
    // eslint-disable-next-line no-control-regex
    .replace(/[\x00-\x08\x0B\x0C\x0E-\x1F\x7F]/g, '');

  // Collapse grid-box separated digits/mask stars (e.g. "1 2 3 4 9 7 1 1 ..." or "6 2 2 8 * * * * 4 5 9 3")
  text = text.replace(
    /(?<![0-9A-Za-z*])(?:[0-9Xx*][ \t]+){5,}[0-9Xx*](?![0-9A-Za-z*])/g,
    (match) => match.replace(/\s+/g, '')
  );

  // Collapse spaced single-character CJK headings/labels like "客 户 服 务 指 南" or "投 保 人 姓 名"
  // while preserving spaces separating distinct multi-character CJK columns (e.g. "陈一 瑞众福临门...")
  text = text.replace(
    /(?<![\u4e00-\u9fa5])[\u4e00-\u9fa5](?:[ \t]+[\u4e00-\u9fa5](?![\u4e00-\u9fa5]))+/g,
    (match) => match.replace(/\s+/g, '')
  );

  // Remove stray spaces between CJK label text and its colon (e.g. "投保人姓名 ： 陈一" -> "投保人姓名： 陈一")
  text = text.replace(/([\u4e00-\u9fa5])\s+([：:])/g, '$1$2');

  return text.replace(/[ \t]+/g, ' ').trim();
}

const READABLE_CHAR =
  /[\u4e00-\u9fff0-9A-Za-z，。、；：！？（）()【】《》“”‘’·—\-%/@#.,:;+]/;

/** Share of characters that are normal Chinese, letters, digits, or punctuation. */
export function readableCharacterRatio(raw: string): number {
  const compact = raw.replace(/\s+/g, '');
  if (!compact) return 1;
  let good = 0;
  for (const ch of compact) {
    if (READABLE_CHAR.test(ch)) good += 1;
  }
  return good / compact.length;
}

/**
 * Inspire/Quadient print PDFs often ship broken ToUnicode maps. The extracted
 * string is long, but most of it is not readable text, so it must not be
 * treated as a successful vector parse.
 */
export function isUnreliableVectorText(raw: string): boolean {
  const compact = raw.replace(/\s+/g, '');
  if (compact.length < 40) return false;
  return readableCharacterRatio(raw) < 0.62;
}

/** A page whose text layer can be compared without reading the whole page image. */
export function pageHasReliableVectorText(
  elements?: PageComparableElements
): boolean {
  if (!elements || elements.needsVisionOcr) return false;
  if (elements.vectorCharCount < 60) return false;
  return !isUnreliableVectorText(elements.fullText);
}

export interface OcrLineBox {
  text: string;
  x0: number;
  y0: number;
  x1: number;
  y1: number;
}

export function dropLinesOverMarks(
  lines: OcrLineBox[],
  marks: OcrLineBox[]
): OcrLineBox[] {
  return lines.filter((line) => {
    const cx = (line.x0 + line.x1) / 2;
    const cy = (line.y0 + line.y1) / 2;
    return !marks.some(
      (mark) =>
        cx >= mark.x0 - 4 &&
        cx <= mark.x1 + 4 &&
        cy >= mark.y0 - 4 &&
        cy <= mark.y1 + 4
    );
  });
}

/**
 * Image pages (cover, service guide) are read column by column. A vertical
 * run of single characters stays a title; short fragments in the same column
 * are joined into one paragraph.
 */
export function arrangeOcrReadingOrder(lines: OcrLineBox[]): {
  headings: string[];
  paragraphs: string[];
  fullText: string;
} {
  const usable = lines
    .map((line) => ({ ...line, text: sanitizePdfText(line.text) }))
    .filter((line) => line.text.length > 0);
  if (usable.length === 0) {
    return { headings: [], paragraphs: [], fullText: '' };
  }

  const sorted = [...usable].sort((a, b) => a.x0 - b.x0 || a.y0 - b.y0);
  const columns: OcrLineBox[][] = [];
  for (const line of sorted) {
    const column = columns.find((group) => Math.abs(group[0].x0 - line.x0) <= 42);
    if (column) column.push(line);
    else columns.push([line]);
  }
  columns.sort((a, b) => a[0].x0 - b[0].x0);

  const headings: string[] = [];
  const paragraphs: string[] = [];

  for (const column of columns) {
    column.sort((a, b) => a.y0 - b.y0);
    let buffer = '';
    let bufferBottom = 0;
    let singles: string[] = [];
    let singleBottom = 0;

    const flushBuffer = () => {
      const text = buffer.trim();
      buffer = '';
      if (!text) return;
      paragraphs.push(text);
      if (text.length <= 16 && !/[。！？；]/.test(text)) headings.push(text);
    };
    const flushSingles = () => {
      if (singles.length >= 2) {
        flushBuffer();
        const title = singles.join('');
        headings.push(title);
        paragraphs.push(title);
        bufferBottom = singleBottom;
      } else if (singles.length === 1) {
        const text = singles[0];
        const continues = buffer.length > 0 && !/[。！？；]$/.test(buffer);
        if (continues) buffer += text;
        else {
          flushBuffer();
          buffer = text;
        }
        bufferBottom = singleBottom;
      }
      singles = [];
    };

    for (const line of column) {
      if (/^[\u4e00-\u9fa5]$/.test(line.text)) {
        singles.push(line.text);
        singleBottom = line.y1;
        continue;
      }
      flushSingles();
      const lineHeight = Math.max(8, line.y1 - line.y0);
      const continues =
        buffer.length > 0 &&
        line.text.length <= 18 &&
        !/[。！？；]$/.test(buffer) &&
        line.y0 - bufferBottom < lineHeight * 1.8;
      if (continues) buffer += line.text;
      else {
        flushBuffer();
        buffer = line.text;
      }
      bufferBottom = line.y1;
    }
    flushSingles();
    flushBuffer();
  }

  return {
    headings: Array.from(new Set(headings)).slice(0, 8),
    paragraphs,
    fullText: paragraphs.join('\n'),
  };
}

function normalizeKeyLabel(label: string): string {
  return label
    .replace(/[：:\s（）()【】\[\]|丨]/g, '')
    .replace(/号码$/, '号')
    .trim();
}

function canonicalizeKvCompareValue(label: string, val: string): string {
  const norm = normalizeCompareValue(val).replace(/[。，、；.,;]+$/, '');
  if (!norm) return '';
  if (/交费方式|交费频率|缴费方式|缴费频率/.test(label)) {
    if (
      [
        '一次交清',
        '趸交',
        '趸缴',
        '一次缴清',
        '一次性交清',
        '一次性缴清',
        '一次性交纳',
        '一次交纳',
      ].includes(norm)
    ) {
      return '一次交清';
    }
    if (['年交', '年缴', '按年交', '按年交纳', '按年缴纳', '每年交'].includes(norm)) return '年交';
    if (['半年交', '半年缴', '按半年交', '按半年交纳'].includes(norm)) return '半年交';
    if (['季交', '季缴', '按季交', '按季交纳'].includes(norm)) return '季交';
    if (['月交', '月缴', '按月交', '按月交纳'].includes(norm)) return '月交';
  }
  if (/保险期间|保障期间/.test(label)) {
    if (['终身', '终生', '被保险人终身', '保至终身', '至终身', '至被保险人终身'].includes(norm)) {
      return '终身';
    }
    const ageM = norm.match(
      /^(?:保?至)?(?:被保险人)?(?:年满)?(\d{1,3})周?岁(?:后的首个(?:保单|保险单?)周年日(?:零时)?)?$/
    );
    if (ageM) return `至${ageM[1]}周岁`;
    const yrM = norm.match(/^(\d{1,3})年(?:期)?$/);
    if (yrM) return `${yrM[1]}年`;
  }
  if (/交费期间|交费年期|缴费期间|缴费年期/.test(label)) {
    if (['一次交清', '趸交', '趸缴', '一次缴清', '一次性交清', '一次性交纳'].includes(norm)) {
      return '一次交清';
    }
    const yrM = norm.match(/^(\d{1,2})年(?:交|缴|期)?$/);
    if (yrM) return `${yrM[1]}年`;
  }
  if (/身故.*受益人|受益人/.test(label)) {
    if (/^(?:按)?法定(?:受益人|继承人|继承|顺序)?(?:[（(][^）)]*[）)])?$/.test(norm)) {
      return '法定';
    }
    const names = val
      .replace(/[（(][^）)]*[）)]/g, '')
      .split(/[、,，;；/\s]+/)
      .map((s) => s.trim())
      .filter(Boolean);
    if (names.length > 1) {
      return Array.from(new Set(names))
        .sort((a, b) => a.localeCompare(b, 'zh-Hans-CN'))
        .join('、');
    }
  }
  if (/证件有效|有效期限|有效期至/.test(label)) {
    const cleanedLong = norm.replace(/[□☐○▢]长期(?:有效)?/g, '');
    if (
      ['长期', '长期有效', '永久', '永久有效', '3000-01-01', '9999-12-31', '9999-01-01'].includes(
        cleanedLong
      )
    ) {
      return '长期';
    }
    const rangeM = cleanedLong.match(
      /^([0-9]{4}[-年/.][0-9]{1,2}[-月/.][0-9]{1,2}日?|[0-9]{8})[至\-—~到](.+)$/
    );
    const target = rangeM ? rangeM[2] : cleanedLong.replace(/^至/, '');
    if (/^(?:长期有效|长期|永久有效|永久)$/.test(target)) return '长期';
    const dM = target.match(/^([0-9]{4})[-年/.]([0-9]{1,2})[-月/.]([0-9]{1,2})日?$/);
    if (dM) {
      return `${dM[1]}-${dM[2].padStart(2, '0')}-${dM[3].padStart(2, '0')}`;
    }
  }
  if (/投保险种|主险产品|险种名称/.test(label)) {
    return norm.replace(/\(/g, '（').replace(/\)/g, '）');
  }
  if (/银行账号|银行卡号|扣款账号|转账账号|交费账号|缴费账号|账户账号|账号/.test(label)) {
    return norm.replace(/[-—–|｜·•]/g, '');
  }
  return norm;
}

function normalizeCompareValue(val: string): string {
  return val.replace(/[\s\u00A0]+/g, '').trim();
}

function inferCategory(label: string): {
  category: PageKeyValueElement['category'];
  importance: PageKeyValueElement['importance'];
} {
  if (/合同号|合同编号|保单号|投保单号|印刷号|生效日|成立日|投保险种|主险产品|险种名称|保险金额|保额|每期保险费|首期保险费|交费期间|交费方式|保险期间/.test(label)) {
    return {
      category: /险种|主险产品|保额|保险金额|保费|交费|期间/.test(label) ? 'plan' : 'policy',
      importance: 'critical',
    };
  }
  if (/投保人/.test(label)) {
    return { category: 'applicant', importance: 'critical' };
  }
  if (/被保险人|被保人|职业|出生日期|年龄|性别|证件/.test(label)) {
    return { category: 'insured', importance: 'critical' };
  }
  if (/受益人|受益/.test(label)) {
    return { category: 'beneficiary', importance: 'critical' };
  }
  if (/客户经理|业务员|网点销售|营业部|机构|支公司/.test(label)) {
    return { category: 'agent', importance: 'standard' };
  }
  if (/银行账号|银行卡号|扣款账号|转账账号|交费账号|缴费账号|账户账号/.test(label)) {
    return { category: 'bank', importance: 'critical' };
  }
  if (/开户行|银行|账号|邮编|地址|电话|E-mail/i.test(label)) {
    return { category: 'bank', importance: 'standard' };
  }
  return { category: 'meta', importance: 'standard' };
}

export function classifyPageSection(
  pageNumber: number,
  cleanText: string,
  hasEmbeddedImages: boolean
): { sectionName: string; pageCode?: string } {
  const codeMatch = cleanText.match(/\b(\d{2}\/\d{2})\b/);
  const pageCode = codeMatch ? codeMatch[1] : undefined;
  const compact = cleanText.replace(/\s+/g, '');
  const head = compact.slice(0, 180);

  if (pageNumber === 1 && compact.length < 80) {
    return { sectionName: '封面 / 风险提示', pageCode };
  }
  if (pageNumber === 2 && compact.length < 80) {
    return { sectionName: '公司简介 (图片页)', pageCode };
  }
  if (compact.includes('公司简介') || compact.includes('公司概况')) {
    return { sectionName: '公司简介', pageCode };
  }

  // 条款目录 / 产品条款导引 (check before 合同目录)
  if (
    head.includes('条款目录') ||
    head.includes('条款阅读指引') ||
    (pageCode && pageCode.endsWith('/18')) ||
    /^\d+\.\d+[\u4e00-\u9fa5]/.test(head) ||
    /条款$/.test(head.slice(0, 40))
  ) {
    return { sectionName: '产品条款', pageCode };
  }

  // 合同目录 must be checked BEFORE 现金价值表 / 保险单 (because 目录 lists them!)
  if (
    head.includes('目录') ||
    (compact.includes('合计：') && compact.includes('保险单') && compact.includes('投保单'))
  ) {
    return { sectionName: '合同目录', pageCode };
  }

  // 个人保险合同扉页
  if (
    (head.includes('个人保险合同') || compact.includes('保单验真') || compact.includes('签章')) &&
    compact.includes('保险合同编号')
  ) {
    return { sectionName: '个人保险合同扉页', pageCode };
  }

  // 批注栏
  if (head.includes('批注栏') || compact.includes('批注栏01/01')) {
    return { sectionName: '批注栏', pageCode };
  }

  // 现金价值表 (including split multi-column headers like "保单年现金...度末价值")
  if (
    head.includes('现金价值表') ||
    head.includes('保单年度末现金价值') ||
    /保单年.*现金.*度末.*价值/.test(head.slice(0, 60))
  ) {
    return { sectionName: '现金价值表', pageCode };
  }

  // 客户服务指南 (must check BEFORE 保险单明细 because P43 交费服务指南 mentions "保险单")
  if (
    head.includes('客户服务指南') ||
    head.includes('交费服务指南') ||
    head.includes('理赔服务指南') ||
    head.includes('保全服务指南') ||
    head.includes('发票服务指南') ||
    /客+户+服+务+指+南+/.test(compact) ||
    compact.includes('客户服务指南0')
  ) {
    return { sectionName: '客户服务指南', pageCode };
  }

  // 保险单明细
  if (
    head.includes('保险单') ||
    head.includes('保险合同编号') ||
    (compact.includes('营业部名称及代码') && compact.includes('银行代理机构名称'))
  ) {
    return { sectionName: '保险单明细', pageCode };
  }

  // 投保提示书 (pages 13-16)
  if (
    head.includes('人身保险投保提示书') ||
    head.includes('投保提示书') ||
    compact.includes('偿付能力报告摘要') ||
    compact.includes('消费维权热线') ||
    compact.includes('如果您选择购买分红保险产品') ||
    compact.includes('如果您为未成年子女购买保险产品')
  ) {
    return { sectionName: '投保提示书', pageCode };
  }

  // 产品说明书 (check before 投保单 / 告知声明 because manuals contain 【投保须知】)
  if (
    head.includes('产品说明书') ||
    compact.includes('产品说明书') ||
    head.includes('利益演示') ||
    head.includes('产品基本特征') ||
    (compact.includes('保险责任') && compact.includes('到达年龄') && compact.includes('给付比例')) ||
    (compact.includes('犹豫期及退保') && !compact.includes('保险合同编号'))
  ) {
    return { sectionName: '产品说明书', pageCode };
  }

  // 投保单 / 告知声明
  if (
    head.includes('个人人身保险投保单') ||
    head.includes('人身保险投保单') ||
    head.includes('指定受益人') ||
    head.includes('年金领取方式') ||
    head.includes('投保人签名') ||
    compact.includes('投保须知') ||
    compact.includes('投保人声明与授权')
  ) {
    return { sectionName: '投保单 / 告知声明', pageCode };
  }

  // 客户须知
  if (head.includes('客户须知') || (pageNumber === 45 && compact.length < 80)) {
    return { sectionName: '客户须知', pageCode };
  }

  // Fallback 产品条款 body continuation (numbered clauses like 2.6, 10.6, (三)...)
  if (
    /\d+\.\d+[\u4e00-\u9fa5]/.test(compact) ||
    compact.includes('被保险人身故') ||
    compact.includes('责任免除') ||
    compact.includes('解除合同') ||
    compact.includes('保险费的支付')
  ) {
    return { sectionName: '产品条款', pageCode };
  }

  if (hasEmbeddedImages && compact.length < 40) {
    return {
      sectionName: pageNumber >= 44 ? '封底 / 附页 (图片页)' : '图片排版页',
      pageCode,
    };
  }

  return { sectionName: `第 ${pageNumber} 页正文`, pageCode };
}

const STACKED_RISK_LABEL_RE = /^(?:投保险种(?:名称)?|主险产品(?:名称)?|主险名称|投保产品|保险产品名称)(?:[（(][^）)]{1,6}[）)])?[：:]?$/;
const RISK_PRODUCT_STOP_RE =
  /签章|有限责任公司|股份有限公司|保单验真|时空保单|合同目录|本栏以下空白|以下空白|特别约定|投保人声明|客户须知|温馨提示/;
const RISK_PRODUCT_SOFT_STOP_RE =
  /基本保险金额|每期保险费|首期保险费|保险期间|保障期间|交费期间|交费年期|交费方式|交费频率/;
const LEFT_COL_KV_PREFIX_RE =
  /^(?:保险合同编号|保单合同号|保单号|保险单号|投保单号|投保单印刷号|投保人姓名|投保人证件(?:类型|号码)|投保人|被保险人姓名|被保险人证件(?:类型|号码)|被保险人|被保人姓名|被保人|合同生效日(?:期)?|生效日(?:期)?|保单生效日(?:期)?|合同成立日(?:期)?|合同签发日(?:期)?|签发日(?:期)?|保单打印日(?:期)?|证件类型|证件号码|证件有效(?:期限|期)?|基本保险金额|每期保险费|首期保险费(?:合计)?|保险期间|保障期间|交费期间|交费年期|交费方式|交费频率)\s*[：:]\s*(?:\d{4}\s*年\s*\d{1,2}\s*月\s*\d{1,2}\s*日?|[^\s]+)(?:\s+|$)/;
const COMPLETE_RISK_SUFFIX_RE =
  /(?:保险|寿险|年金|医疗|重疾|护理|意外|两全|分红型|万能型|投资连结型|计划|条款|医疗险|重疾险|意外险|护理险)[）)]?$/;
const RISK_KEYWORD_RE =
  /(?:终身寿险|定期寿险|养老年金保险|年金保险|重大疾病保险|特定疾病保险|疾病保险|两全保险|意外伤害保险|意外保险|医疗保险|护理保险|失能收入损失保险|人寿保险|健康保险|综合保险|保障计划|保险计划|医疗险|重疾险|意外险|护理险|寿险|保险(?:[（(][^）)]*[）)])?)$/;
const RISK_LEADING_TAG_RE =
  /^(?:(?:主险|主合同|主险名称|主险产品)\s*[：:]\s*|(?:[（([【](?:主险|主合同)[）)\]】]\s*)|(?:[0-9]{1,2}\s*[、.．]\s*|[（(][0-9]{1,2}[）)]\s*|[•·▪■●◆]\s*))/;
const RISK_TABLE_TAIL_RE =
  /\s+(?:RMB|CNY|¥|￥|[0-9]{1,3}(?:,[0-9]{3})+(?:\.[0-9]+)?|[0-9]+\.[0-9]{2}|被保险人终身|终身|一次交清|一次性交清|趸交|趸缴|年交|年缴|半年交|季交|月交|至\s*[0-9一二两三四五六七八九十]{1,3}\s*周?岁|[0-9]{1,3}\s*年期?(?:\s|$)).*$/;
const TOC_PAGE_RE = /(?:^|\n)\s*(?:合\s*同\s*目\s*录|目\s*录)\s*(?:\n|$)/;

function hasUnclosedParen(text: string): boolean {
  const opens = (text.match(/[（(]/g) || []).length;
  const closes = (text.match(/[）)]/g) || []).length;
  return opens > closes;
}

export function isTocPageText(text: string): boolean {
  return TOC_PAGE_RE.test(text || '');
}

export function isPersonalContractPageText(text: string): boolean {
  const s = text || '';
  if (isDemoIllustrationPageText(s) || isTocPageText(s)) return false;
  return /个\s*人\s*保\s*险\s*合\s*同/.test(s);
}

export function isDemoIllustrationPageText(text: string): boolean {
  const s = text || '';
  return (
    /(?:【\s*利益演示\s*】|保单利益演示|投保举例|利益演示表|演示假设)/.test(s) &&
    !/(?:个\s*人\s*保\s*险\s*合\s*同|保险合同编号|保单合同号)/.test(s)
  );
}

export function hasExplicitCoverRiskLabel(lines: string[], onlyToubaoLabel = false): boolean {
  if (isTocPageText((lines || []).join('\n'))) return false;
  const rx = onlyToubaoLabel
    ? /(?:^|[\s|｜【[])投保险种(?:名称)?(?:[（(][^）)]{1,6}[）)])?(?:[：:】\]]|\s*$)/
    : /(?:^|[\s|｜【[])(?:投保险种(?:名称)?|主险产品(?:名称)?|主险名称)(?:[（(][^）)]{1,6}[）)])?(?:[：:】\]]|\s*$)/;
  for (const raw of lines || []) {
    const line = sanitizePdfText(raw);
    if (!line || /[。？！；]/.test(line)) continue;
    if (rx.test(line)) {
      return true;
    }
  }
  return false;
}

function cleanRiskCandidateText(raw: string): string {
  let s = sanitizePdfText(raw).replace(/^[：:\s|｜《〈]+/, '');
  for (let pass = 0; pass < 3; pass += 1) {
    const next = s.replace(RISK_LEADING_TAG_RE, '');
    if (next === s) break;
    s = next;
  }
  return s
    .replace(/^[：:\s|｜《〈]+/, '')
    .replace(/[。，、；.,;\s|｜》〉]+$/, '')
    .replace(/([\u4e00-\u9fa5])\s+([（(])/g, '$1$2')
    .replace(/([）)])\s+([\u4e00-\u9fa5])/g, '$1$2')
    .trim();
}

function extractRiskFromTableRowText(raw: string): string {
  const s = sanitizePdfText(raw)
    .replace(/^(?:\d{4,8}|主险|附加险)\s+/, '')
    .replace(RISK_TABLE_TAIL_RE, '');
  return cleanRiskCandidateText(s);
}

const PAREN_CONTENT_RE = /[（(][^（）()]{1,40}[）)]/g;

function hasDisallowedRiskPunct(text: string, allowUnclosedParenComma = false): boolean {
  if (/[：:。？！；]/.test(text)) return true;
  if (allowUnclosedParenComma) return false;
  const outsideParens = text.replace(PAREN_CONTENT_RE, '');
  return /[，,]/.test(outsideParens);
}

function isPlausibleRiskValue(text: string): boolean {
  if (!text || text.length < 4 || text.length > 80) return false;
  if (/^[0-9.%¥￥\-—/]+$/.test(text)) return false;
  if (hasDisallowedRiskPunct(text)) return false;
  if (RISK_PRODUCT_STOP_RE.test(text) || RISK_PRODUCT_SOFT_STOP_RE.test(text)) return false;
  if (/^(?:投保人|被保险人|被保人|受益人|保险合同编号|保单号|基本保险金额|每期保险费|险种名称|投保险种|为|的|是|有|可|将|应|请|如|若|您|本|该|其|并|及|与|按|由|自|经)/.test(text)) {
    return false;
  }
  if (/(?:一览表|明细表|列表|信息|清单|说明|代码|编码|名称)$/.test(text)) return false;
  return /[\u4e00-\u9fa5]{2,}/.test(text);
}

function isPlausibleRiskContinuation(text: string, prev: string): boolean {
  if (!text || text.length > 40) return false;
  if (/^[0-9.%¥￥\-—/]+$/.test(text)) return false;
  if (hasDisallowedRiskPunct(text, hasUnclosedParen(prev))) return false;
  if (RISK_PRODUCT_STOP_RE.test(text) || RISK_PRODUCT_SOFT_STOP_RE.test(text)) return false;
  if (/^(?:投保人|被保险人|被保人|受益人|保险合同编号|保单号|基本保险金额|每期保险费|险种名称|投保险种)/.test(text)) {
    return false;
  }
  if (hasUnclosedParen(prev) && /^[\u4e00-\u9fa5A-Za-z0-9.·\-，,、]{0,24}[）)]$/.test(text)) {
    return true;
  }
  if (/^[）)]|^[（(][^）)]{1,20}[）)]$/.test(text)) {
    return true;
  }
  if (/^(?:险|寿险|保险|年金|医疗|重疾|护理|意外|两全|计划|条款|分红型|万能型|投资连结型)(?:[（(][^）)]*[）)])?$/.test(text)) {
    return true;
  }
  if (!COMPLETE_RISK_SUFFIX_RE.test(prev) && /[\u4e00-\u9fa5]/.test(text) && text.length <= 24) {
    return true;
  }
  return false;
}

function joinWrappedRiskLines(rows: Array<{ text: string; gap: number }>): string[] {
  const merged: string[] = [];
  for (const row of rows) {
    const t = cleanRiskCandidateText(row.text);
    if (!t) continue;
    if (merged.length > 0) {
      const prev = merged[merged.length - 1];
      const looksContinuation =
        hasUnclosedParen(prev) ||
        /^[）)]|^[（(][^）)]+[）)]$/.test(t) ||
        (!COMPLETE_RISK_SUFFIX_RE.test(prev) && row.gap <= 28) ||
        (/^(?:险|寿险|保险)(?:[（(][^）)]*[）)])?$/.test(t) && row.gap <= 28);
      if (
        looksContinuation &&
        (isPlausibleRiskValue(t) || isPlausibleRiskContinuation(t, prev)) &&
        (prev + t).length <= 80
      ) {
        merged[merged.length - 1] = `${prev}${t}`;
        continue;
      }
    }
    if (!isPlausibleRiskValue(t)) continue;
    merged.push(t);
  }
  return merged;
}

/**
 * Extracts "投保险种 / 主险产品" using exact 2D PDF coordinates so two-column
 * cover pages (e.g. left column: 保险合同编号/投保人姓名/被保险人姓名, right column:
 * stacked 投保险种 + product name) never interleave or truncate.
 */
export function extractStackedRiskPlansFromItems(items: PdfTextItem[], options?: { onlyToubaoLabel?: boolean }): string[] {
  if (!items || items.length === 0) return [];

  const usable = items
    .map((it) => ({
      ...it,
      clean: sanitizePdfText(it.str),
      width: it.width || Math.max(8, sanitizePdfText(it.str).length * 9),
      height: it.height || 11,
    }))
    .filter((it) => it.clean.length > 0);
  if (usable.length === 0) return [];

  // Group items into horizontal rows (Y within 4.5pt)
  const sorted = [...usable].sort((a, b) =>
    Math.abs(a.y - b.y) > 4.5 ? b.y - a.y : a.x - b.x
  );
  const rows: Array<typeof usable> = [];
  for (const it of sorted) {
    const last = rows[rows.length - 1];
    if (last && Math.abs(last[0].y - it.y) <= 4.5) last.push(it);
    else rows.push([it]);
  }
  rows.forEach((r) => r.sort((a, b) => a.x - b.x));

  // Locate a label cluster matching 投保险种 / 主险产品 / 投保产品
  type LabelHit = { x0: number; x1: number; y: number; h: number; leftColMaxX: number; rowItems: typeof usable };
  let labelHit: LabelHit | null = null;

  for (const row of rows) {
    // Split row into horizontal column clusters (gap > 20pt starts a new column cluster)
    const clusters: Array<typeof usable> = [];
    for (const it of row) {
      const prevCluster = clusters[clusters.length - 1];
      const prevItem = prevCluster?.[prevCluster.length - 1];
      const prevRight = prevItem ? prevItem.x + prevItem.width : -9999;
      if (prevCluster && it.x - prevRight <= 20) prevCluster.push(it);
      else clusters.push([it]);
    }

    for (let ci = 0; ci < clusters.length; ci++) {
      const cl = clusters[ci];
      const clText = sanitizePdfText(cl.map((c) => c.str).join(' '));
      const x0 = cl[0].x;
      const lastIt = cl[cl.length - 1];
      const x1 = lastIt.x + lastIt.width;
      const y = cl.reduce((acc, c) => acc + c.y, 0) / cl.length;
      const h = Math.max(...cl.map((c) => c.height));

      const onlyToubao = Boolean(options?.onlyToubaoLabel);
      const inlineRx = onlyToubao
        ? /^投保险种(?:名称)?(?:[（(][^）)]{1,6}[）)])?\s*[：:]\s*(.+)$/
        : /^(?:投保险种(?:名称)?|主险产品(?:名称)?|主险名称|投保产品|保险产品名称)(?:[（(][^）)]{1,6}[）)])?\s*[：:]\s*(.+)$/;
      const stackedRx = onlyToubao
        ? /^投保险种(?:名称)?(?:[（(][^）)]{1,6}[）)])?[：:]?$/
        : STACKED_RISK_LABEL_RE;
      // Case A: Inline "投保险种：瑞众..." within the same cluster
      const inlineM = clText.match(inlineRx);
      if (inlineM?.[1]) {
        const val = cleanRiskCandidateText(inlineM[1]);
        if (isPlausibleRiskValue(val)) return [val];
      }

      if (stackedRx.test(clText)) {
        // Check if there is an immediate right-hand value on the exact same row
        const rightCluster = clusters[ci + 1];
        if (rightCluster) {
          const rightText = cleanRiskCandidateText(rightCluster.map((c) => c.str).join(' '));
          if (isPlausibleRiskValue(rightText) && !STACKED_RISK_LABEL_RE.test(rightText)) {
            return [rightText];
          }
        }
        const leftColMaxX =
          ci > 0
            ? Math.max(...clusters[ci - 1].map((c) => c.x + c.width))
            : -Infinity;
        labelHit = { x0, x1, y, h, leftColMaxX, rowItems: row };
        break;
      }
    }
    if (labelHit) break;
  }

  if (!labelHit) return [];

  // Column X lower bound: prevent left-column bleed while tolerating centered headings over wider product names
  const minColX =
    Number.isFinite(labelHit.leftColMaxX) && labelHit.leftColMaxX < labelHit.x0
      ? Math.max(labelHit.leftColMaxX + 8, Math.min(labelHit.x0 - 24, (labelHit.leftColMaxX + labelHit.x0) / 2))
      : labelHit.x0 - 80;
  const maxColX = labelHit.x0 + 380;

  // Collect items strictly below the label within the same vertical column band
  const belowItems = usable.filter(
    (it) =>
      it.y < labelHit!.y - 2 &&
      labelHit!.y - it.y <= 180 &&
      it.x >= minColX &&
      it.x <= maxColX
  );
  if (belowItems.length === 0) return [];

  belowItems.sort((a, b) => (Math.abs(a.y - b.y) > 4.5 ? b.y - a.y : a.x - b.x));
  const belowRows: Array<{ y: number; text: string }> = [];
  for (const it of belowItems) {
    const last = belowRows[belowRows.length - 1];
    if (last && Math.abs(last.y - it.y) <= 4.5) {
      last.text = `${last.text} ${it.str}`;
    } else {
      belowRows.push({ y: it.y, text: it.str });
    }
  }

  const candidateRows: Array<{ text: string; gap: number }> = [];
  let prevY = labelHit.y;
  for (const r of belowRows) {
    const gap = prevY - r.y;
    const maxAllowedGap = candidateRows.length === 0 ? Math.max(64, labelHit.h * 5.0) : Math.max(32, labelHit.h * 3.0);
    if (gap > maxAllowedGap) break;
    const cleaned = cleanRiskCandidateText(r.text);
    if (!cleaned) continue;
    if (RISK_PRODUCT_STOP_RE.test(cleaned) || RISK_PRODUCT_SOFT_STOP_RE.test(cleaned) || /[：:]/.test(cleaned)) break;
    candidateRows.push({ text: cleaned, gap });
    prevY = r.y;
  }

  return joinWrappedRiskLines(candidateRows);
}

/**
 * Fallback text-line extractor for "投保险种 / 主险产品" when 2D PDF coordinates
 * are unavailable (e.g. plain-text tests or OCR output). Safely skips interleaved
 * left-column KV lines and supports wrapped multi-line product names.
 */
export function extractStackedRiskPlansFromLines(
  lines: string[],
  options?: { onlyToubaoLabel?: boolean },
): string[] {
  if (!lines || lines.length === 0) return [];
  const onlyToubao = Boolean(options?.onlyToubaoLabel);
  const labelDetectRx = onlyToubao
    ? /(?:^|[\s|｜【[])投保险种(?:名称)?(?:[（(][^）)]{1,6}[）)])?(?:[：:\s】\]]|$|[\u4e00-\u9fa5《〈])/
    : /(?:^|[\s|｜【[])(?:投保险种(?:名称)?|主险产品(?:名称)?|主险名称|投保产品|保险产品名称)(?:[（(][^）)]{1,6}[）)])?(?:[：:\s】\]]|$|[\u4e00-\u9fa5《〈])/;
  const inlineRx = onlyToubao
    ? /(?:^|[\s|｜【[])投保险种(?:名称)?(?:[（(][^）)]{1,6}[）)])?(?:\s*[】\]]\s*)?(\s*[：:]\s*|\s+|(?=[\u4e00-\u9fa5《〈]{2,}))([^\n|｜]+)$/
    : /(?:^|[\s|｜【[])(?:投保险种(?:名称)?|主险产品(?:名称)?|主险名称|投保产品|保险产品名称)(?:[（(][^）)]{1,6}[）)])?(?:\s*[】\]]\s*)?(\s*[：:]\s*|\s+|(?=[\u4e00-\u9fa5《〈]{2,}))([^\n|｜]+)$/;

  for (let i = 0; i < lines.length; i++) {
    const line = sanitizePdfText(lines[i]);
    if (!labelDetectRx.test(line)) {
      continue;
    }
    if (/[。？！；]/.test(line)) continue;

    // 1. Inline value after 投保险种[：:]? on the same line (including OCR-glued "投保险种瑞众...")
    const inlineM = line.match(inlineRx);
    if (inlineM?.[2]) {
      const sep = inlineM[1] || '';
      const candidate = cleanRiskCandidateText(
        inlineM[2].split(/(?:保险合同编号|保单号|投保人|被保险人|基本保险金额|每期保险费|保险期间|交费)/)[0]
      );
      const sepIsExplicit = /[：:\s]/.test(sep);
      if (isPlausibleRiskValue(candidate) && (sepIsExplicit || COMPLETE_RISK_SUFFIX_RE.test(candidate))) {
        const rows: Array<{ text: string; gap: number }> = [{ text: candidate, gap: 12 }];
        for (let k = i + 1; k <= Math.min(i + 2, lines.length - 1); k++) {
          const nextClean = cleanRiskCandidateText(lines[k]);
          if (
            isPlausibleRiskContinuation(nextClean, rows[rows.length - 1].text) &&
            (hasUnclosedParen(rows[rows.length - 1].text) ||
              !COMPLETE_RISK_SUFFIX_RE.test(rows[rows.length - 1].text) ||
              /^(?:险|寿险|保险)(?:[（(][^）)]*[）)])?$/.test(nextClean) ||
              /^[（(][^）)]+[）)]$/.test(nextClean))
          ) {
            rows.push({ text: nextClean, gap: 14 });
          } else {
            break;
          }
        }
        const joined = joinWrappedRiskLines(rows);
        if (joined.length > 0) return joined;
      }
    }

    // 2. Stacked layout: 投保险种 appears at end of a two-column line or on its own line;
    //    scan following lines while skipping interleaved left-column KV lines.
    const collected: Array<{ text: string; gap: number }> = [];
    for (let j = i + 1; j <= Math.min(i + 14, lines.length - 1); j++) {
      const rawNext = sanitizePdfText(lines[j]);
      if (!rawNext) continue;

      // Handle two-column same-Y merge FIRST before stop-word checks
      if (LEFT_COL_KV_PREFIX_RE.test(rawNext)) {
        const stripped = cleanRiskCandidateText(rawNext.replace(LEFT_COL_KV_PREFIX_RE, ''));
        if (
          stripped &&
          ((isPlausibleRiskValue(stripped) &&
            (collected.length > 0 || RISK_KEYWORD_RE.test(stripped) || stripped.length >= 6)) ||
            (collected.length > 0 &&
              isPlausibleRiskContinuation(stripped, collected[collected.length - 1].text)))
        ) {
          collected.push({ text: stripped, gap: 16 });
        }
        continue;
      }
      if (RISK_PRODUCT_STOP_RE.test(rawNext)) break;
      if (RISK_PRODUCT_SOFT_STOP_RE.test(rawNext)) {
        if (collected.length > 0) break;
        continue;
      }
      let cleanedNext = cleanRiskCandidateText(rawNext);
      if (/[：:]/.test(cleanedNext)) {
        if (collected.length > 0) break;
        continue;
      }
      if (!isPlausibleRiskValue(cleanedNext) && RISK_TABLE_TAIL_RE.test(rawNext)) {
        const tableCand = extractRiskFromTableRowText(rawNext);
        if (
          isPlausibleRiskValue(tableCand) &&
          (RISK_KEYWORD_RE.test(tableCand) || COMPLETE_RISK_SUFFIX_RE.test(tableCand))
        ) {
          cleanedNext = tableCand;
        }
      }
      if (
        isPlausibleRiskValue(cleanedNext) ||
        (collected.length > 0 &&
          isPlausibleRiskContinuation(cleanedNext, collected[collected.length - 1].text))
      ) {
        collected.push({ text: cleanedNext, gap: 16 });
        const nextPeek = j + 1 < lines.length ? cleanRiskCandidateText(lines[j + 1]) : '';
        const nextIsRiskCont =
          Boolean(nextPeek) &&
          (isPlausibleRiskContinuation(nextPeek, collected[collected.length - 1].text) ||
            RISK_KEYWORD_RE.test(nextPeek));
        const combinedSoFar = collected.map((c) => c.text).join('');
        if (
          COMPLETE_RISK_SUFFIX_RE.test(combinedSoFar) &&
          !hasUnclosedParen(combinedSoFar) &&
          !nextIsRiskCont
        ) {
          break;
        }
      } else if (collected.length > 0) {
        break;
      }
    }

    const joined = joinWrappedRiskLines(collected);
    if (joined.length > 0) return joined;
  }

  return [];
}

const BANK_ACCOUNT_LABEL_RE =
  /(?:银行账号|银行卡号|扣款账号|转账账号|交费账号|缴费账号|账户账号|银行账户)/;
const BANK_ACCOUNT_EXACT_LABEL_RE =
  /^(?:银行账号|银行卡号|扣款账号|转账账号|交费账号|缴费账号|账户账号|银行账户)[：:]?$/;

function cleanBankAccountToken(raw: string): string | null {
  const cleaned = raw.replace(/[\s|｜\-—–·•]+/g, '');
  if (!/^[0-9*]{8,30}$/.test(cleaned)) return null;
  const digitCount = (cleaned.match(/[0-9]/g) || []).length;
  if (digitCount < 6) return null;
  return cleaned;
}

/**
 * Extracts a bank account / card number using exact 2D PDF coordinates so grid-box
 * layouts (e.g. "银行账号 | 1 | 2 | 3 | 4 | ... | 3 |") with baseline offsets or
 * consecutive identical digits (like "1 1") are assembled accurately without loss.
 */
export function extractBankAccountFromItems(items: PdfTextItem[]): string | null {
  if (!items || items.length === 0) return null;

  const usable = items
    .map((it) => ({
      ...it,
      clean: sanitizePdfText(it.str),
      width: it.width || Math.max(4, sanitizePdfText(it.str).length * 7),
      height: it.height || 8,
    }))
    .filter((it) => it.clean.length > 0);
  if (usable.length === 0) return null;

  type LabelBox = { x0: number; x1: number; y: number; h: number };
  let labelBox: LabelBox | null = null;

  for (let i = 0; i < usable.length; i++) {
    const it = usable[i];
    // Case 1: Inline "银行账号：1234..." or "银行账号 1234..." inside one text item
    const inlineM = it.clean.match(
      /(?:银行账号|银行卡号|扣款账号|转账账号|交费账号|缴费账号|账户账号|银行账户)[：:\s]*([0-9*\s\-—–|｜]{8,48})/
    );
    if (inlineM?.[1]) {
      const cleaned = cleanBankAccountToken(inlineM[1]);
      if (cleaned) return cleaned;
    }

    if (BANK_ACCOUNT_EXACT_LABEL_RE.test(it.clean)) {
      labelBox = { x0: it.x, x1: it.x + it.width, y: it.y, h: it.height };
      break;
    }

    // Handle split label items: "银行" + "账号"/"卡号" horizontally or stacked
    if (/^(?:银行|扣款|转账|交费|缴费)$/.test(it.clean)) {
      const partner = usable.find(
        (other, idx) =>
          idx !== i &&
          /^(?:账号|卡号|账户)[：:]?$/.test(other.clean) &&
          ((Math.abs(other.y - it.y) <= 5 && other.x >= it.x && other.x - (it.x + it.width) <= 16) ||
            (Math.abs(other.x - it.x) <= 16 && it.y - other.y > 0 && it.y - other.y <= 16))
      );
      if (partner) {
        labelBox = {
          x0: Math.min(it.x, partner.x),
          x1: Math.max(it.x + it.width, partner.x + partner.width),
          y: (it.y + partner.y) / 2,
          h: Math.max(it.height, partner.height, Math.abs(it.y - partner.y) + 6),
        };
        break;
      }
    }
  }

  if (!labelBox) return null;

  // Case 2: Grid-box / right-hand cells in the same horizontal row band
  const rowTol = Math.max(8, labelBox.h * 1.15);
  const rightItems = usable
    .filter(
      (it) =>
        Math.abs(it.y - labelBox!.y) <= rowTol &&
        it.x >= labelBox!.x1 - 2
    )
    .sort((a, b) => a.x - b.x);

  const collectedTokens: string[] = [];
  let prevX = -9999;
  let prevClean = '';
  for (const it of rightItems) {
    if (/^[|｜]$/.test(it.clean)) continue;
    // Deduplicate only true faux-bold double strikes (never adjacent grid-box digits like "1" "1")
    const dupThresh = it.clean.length === 1 ? 2.0 : 6.0;
    if (it.clean === prevClean && Math.abs(it.x - prevX) <= dupThresh) {
      continue;
    }
    if (/^[0-9*\-—–·•]+$/.test(it.clean)) {
      collectedTokens.push(it.clean);
      prevX = it.x;
      prevClean = it.clean;
      continue;
    }
    // Stop when hitting another field label or prose column to the right
    if (collectedTokens.length > 0 || /[：:]/.test(it.clean) || /[\u4e00-\u9fa5]{2,}/.test(it.clean)) {
      break;
    }
  }

  if (collectedTokens.length > 0) {
    const joined = cleanBankAccountToken(collectedTokens.join(''));
    if (joined) return joined;
  }

  // Case 3: Stacked below the label (e.g. label header row -> grid-box digit row below)
  const belowItems = usable
    .filter(
      (it) =>
        labelBox!.y - it.y > 2 &&
        labelBox!.y - it.y <= 36 &&
        it.x >= labelBox!.x0 - 24 &&
        /^[0-9*\-—–·•]+$/.test(it.clean)
    )
    .sort((a, b) => (Math.abs(a.y - b.y) > 5 ? b.y - a.y : a.x - b.x));

  if (belowItems.length > 0) {
    const firstY = belowItems[0].y;
    const firstRow = belowItems.filter((it) => Math.abs(it.y - firstY) <= 5).sort((a, b) => a.x - b.x);
    const stackedTokens: string[] = [];
    let pX = -9999;
    let pC = '';
    for (const it of firstRow) {
      const dupThresh = it.clean.length === 1 ? 2.0 : 6.0;
      if (it.clean === pC && Math.abs(it.x - pX) <= dupThresh) continue;
      stackedTokens.push(it.clean);
      pX = it.x;
      pC = it.clean;
    }
    const joined = cleanBankAccountToken(stackedTokens.join(''));
    if (joined) return joined;
  }

  return null;
}

/**
 * Fallback text-line extractor for 银行账号 / 银行卡号 supporting uncoloned grid-box
 * rows, 4-digit grouped numbers, masked '*', pipe borders from OCR, and next-line values.
 */
export function extractBankAccountFromLines(lines: string[]): string | null {
  if (!lines || lines.length === 0) return null;

  for (let i = 0; i < lines.length; i++) {
    const line = sanitizePdfText(lines[i]);
    if (!BANK_ACCOUNT_LABEL_RE.test(line)) continue;
    if (/[。？！；]/.test(line)) continue;

    // 1. Same-line match (with or without colon, allowing spaces/pipes/hyphens inside the number)
    const sameLineM = line.match(
      /(?:银行账号|银行卡号|扣款账号|转账账号|交费账号|缴费账号|账户账号|银行账户)[：:\s|｜]*((?:[0-9*][ \t|｜\-—–·•]*){8,32})/
    );
    if (sameLineM?.[1]) {
      const cleaned = cleanBankAccountToken(sameLineM[1]);
      if (cleaned) return cleaned;
    }

    // 2. Stacked next-line fallback (when label sits in header row above the grid boxes)
    for (let j = i + 1; j <= Math.min(i + 2, lines.length - 1); j++) {
      const nextLine = sanitizePdfText(lines[j]);
      if (!nextLine || /[。？！；：:]/.test(nextLine)) break;
      const nextM = nextLine.match(/(?<![0-9A-Za-z*])((?:[0-9*][ \t|｜\-—–·•]*){8,32})(?![0-9A-Za-z*])/);
      if (nextM?.[1]) {
        const cleaned = cleanBankAccountToken(nextM[1]);
        if (cleaned) return cleaned;
      }
    }
  }

  return null;
}

/**
 * Extracts structured Key-Value pairs from sanitized PDF lines (with optional 2D item coordinates
 * for stacked/two-column fields like cover-page "投保险种" and grid-box "银行账号").
 */
export function extractKeyValuesFromLines(
  lines: string[],
  pageNumber: number,
  items?: PdfTextItem[]
): PageKeyValueElement[] {
  const results: PageKeyValueElement[] = [];
  const seen = new Set<string>();

  const pushKv = (rawLabel: string, rawVal: string) => {
    const label = rawLabel.replace(/^[|｜\s]+|[|｜\s]+$/g, '').trim();
    if (!label || label.length > 18 || label.length < 2) return;
    if (/^[0-9]/.test(label)) return;
    if (/^(?:第|注|本|如|若|请|温馨|您|因|根据|★)/.test(label)) return;
    let value = rawVal.replace(/^[：:\s]+/, '').trim() || '(空白)';
    if (BANK_ACCOUNT_LABEL_RE.test(label)) {
      const normalizedBank = cleanBankAccountToken(value);
      if (normalizedBank) value = normalizedBank;
    }
    const key = `${normalizeKeyLabel(label)}=${value}`;
    if (seen.has(key)) return;
    seen.add(key);

    const { category, importance } = inferCategory(label);
    results.push({
      id: `P${pageNumber}-KV-${results.length + 1}`,
      label,
      value,
      category,
      importance,
      source: 'vector',
    });
  };

  for (let i = 0; i < lines.length; i++) {
    const line = sanitizePdfText(lines[i]);
    // Inject separator before packed multi-column labels that had <4pt gap in PDF
    // and split trailing uncoloned right-column headings (e.g. "保险合同编号： 8808... 投保险种")
    const normalizedLine = line
      .replace(
        /(?!^)(?=(?:币值单位|合同成立日|投保单号|性别|证件类型|证件号码|证件有效期限|证件有效期|联系电话|出生日期|职业|邮编|网点销售人员工号|银行代理机构名称|银行账号|银行卡号)\s*[：:])/g,
        ' | '
      )
      .replace(/\s+(?=(?:投保险种|主险产品|投保产品)(?:\s*$|\s*[：:]))/g, ' | ');
    const segments = normalizedLine.split(/\s*[|｜]\s*/);
    for (const seg of segments) {
      const parts = seg.split(
        /\s+(?=[\u4e00-\u9fa5A-Za-z][\u4e00-\u9fa5A-Za-z/（）()]{1,15}\s*[：:])/
      );
      for (const part of parts) {
        const m = part.match(
          /^([\u4e00-\u9fa5A-Za-z][\u4e00-\u9fa5A-Za-z/（）()]{1,16})\s*[：:]\s*(.*)$/
        );
        if (m) {
          pushKv(m[1], m[2]);
        }
      }
    }

    // Tabular insurance plan header -> extract 基本保险金额 & 每期保险费 from following data row
    if (/基本保险金额/.test(line) && /每期保险费/.test(line) && i + 1 < lines.length) {
      const dataRow = lines[i + 1];
      const amounts = dataRow.match(/(?:RMB|CNY|¥|￥)\s*[0-9,]+\.\d{2}/gi) || [];
      if (amounts[0]) pushKv('基本保险金额', amounts[0].replace(/\s+/g, ''));
      if (amounts[1]) pushKv('每期保险费', amounts[1].replace(/\s+/g, ''));
    }
  }

  // Extract stacked/two-column "投保险种" if not already captured by inline colon parsing
  const hasRiskPlanKv = results.some((kv) =>
    /^(?:投保险种|主险产品|投保产品)$/.test(normalizeKeyLabel(kv.label))
  );
  if (!hasRiskPlanKv) {
    const riskPlans =
      items && items.length > 0
        ? extractStackedRiskPlansFromItems(items)
        : [];
    const resolvedPlans =
      riskPlans.length > 0 ? riskPlans : extractStackedRiskPlansFromLines(lines);
    if (resolvedPlans.length > 0) {
      pushKv('投保险种', resolvedPlans.join('、'));
    }
  }

  // Extract grid-box / uncoloned "银行账号" / "银行卡号" if not already captured
  const hasBankAccKv = results.some(
    (kv) =>
      BANK_ACCOUNT_LABEL_RE.test(normalizeKeyLabel(kv.label)) &&
      kv.value !== '(空白)'
  );
  if (!hasBankAccKv) {
    const fromItems =
      items && items.length > 0 ? extractBankAccountFromItems(items) : null;
    const bankAcc = fromItems || extractBankAccountFromLines(lines);
    if (bankAcc) {
      pushKv('银行账号', bankAcc);
    }
  }

  return results;
}

function cashRow(
  label: string,
  value: string
): { year: number; label: string; value: string } | null {
  const year = parseInt(label, 10);
  if (!Number.isFinite(year) || year < 1 || year > 120) return null;
  return { year, label, value };
}

/**
 * Cash-value pages are several vertical columns, not one left-to-right line.
 * Pair each year column with the value column immediately to its right.
 */
export function extractCashValueRowsFromItems(
  items: PdfTextItem[]
): Array<{ year: number; label: string; value: string }> {
  const cells = items
    .map((item) => ({
      text: sanitizePdfText(item.str),
      x: item.x,
      y: item.y,
    }))
    .filter((cell) => /^(?:\d{1,3}(?:及以上)?|[0-9,]+\.\d{2})$/.test(cell.text));
  if (cells.length < 4) return [];

  const ordered = [...cells].sort((a, b) => a.x - b.x || b.y - a.y);
  const columns: Array<typeof ordered> = [];
  for (const cell of ordered) {
    const column = columns[columns.length - 1];
    if (column && Math.abs(column[0].x - cell.x) <= 16) column.push(cell);
    else columns.push([cell]);
  }

  const kindOf = (column: typeof ordered): 'year' | 'value' | 'mixed' => {
    let years = 0;
    let values = 0;
    for (const cell of column) {
      if (cell.text.includes('.')) values += 1;
      else years += 1;
    }
    if (years > 0 && values === 0) return 'year';
    if (values > 0 && years === 0) return 'value';
    return 'mixed';
  };

  const rows: Array<{ year: number; label: string; value: string }> = [];
  const used = new Set<number>();
  columns.forEach((column, index) => {
    if (kindOf(column) !== 'year') return;
    let valueIndex = -1;
    for (let next = index + 1; next < columns.length; next++) {
      const kind = kindOf(columns[next]);
      if (kind === 'year') break;
      if (kind === 'value' && !used.has(next)) {
        valueIndex = next;
        break;
      }
    }
    if (valueIndex < 0) return;
    used.add(valueIndex);
    const valueColumn = columns[valueIndex];
    for (const yearCell of column) {
      const valueCell = [...valueColumn].sort(
        (a, b) => Math.abs(a.y - yearCell.y) - Math.abs(b.y - yearCell.y)
      )[0];
      if (!valueCell || Math.abs(valueCell.y - yearCell.y) > 8) continue;
      const row = cashRow(yearCell.text, valueCell.text);
      if (row) rows.push(row);
    }
  });
  rows.sort((a, b) => a.year - b.year);
  return rows;
}

/**
 * Extracts tabular structures from sanitized PDF lines (Cash Values, Plan Summary, TOC, Age Ratio)
 */
function extractTablesFromLines(
  lines: string[],
  sectionName: string,
  pageNumber: number,
  items: PdfTextItem[] = []
): PageTableElement[] {
  const tables: PageTableElement[] = [];

  // 1. Cash Value multi-column table
  if (sectionName.includes('现金价值')) {
    const fromItems = extractCashValueRowsFromItems(items);
    const cashRows: Array<{ year: number; label: string; value: string }> =
      fromItems.length > 0 ? fromItems : [];
    if (cashRows.length === 0) {
      for (const line of lines) {
        // Match repeating pairs like "1 1921.00 19 42240.25 37 78863.80 55 129377.70"
        const pairMatches = Array.from(
          line.matchAll(/\b(\d{1,3}(?:及以上)?)\s+([0-9,]+\.\d{2})\b/g)
        );
        for (const m of pairMatches) {
          const row = cashRow(m[1], m[2]);
          if (row) cashRows.push(row);
        }
      }
      cashRows.sort((a, b) => a.year - b.year);
    }
    if (cashRows.length > 0) {
      cashRows.sort((a, b) => a.year - b.year);
      tables.push({
        id: `P${pageNumber}-TBL-CASH`,
        title: '现金价值明细表 (按保单年度排序)',
        headers: ['保单年度', '现金价值 (元)'],
        rows: cashRows.map((r) => [r.label, r.value]),
        source: 'vector',
      });
    }
  }

  // 2. Policy / Application Insurance Plan rows
  if (sectionName.includes('保险单') || sectionName.includes('投保单')) {
    const planRows: string[][] = [];
    for (const line of lines) {
      if (/(?:RMB|¥|￥)?\s*[0-9,]+\.\d{2}/.test(line) && /(终身|年交|一次交清|\d+年)/.test(line)) {
        planRows.push([line.trim()]);
      }
    }
    if (planRows.length > 0) {
      tables.push({
        id: `P${pageNumber}-TBL-PLAN`,
        title: '保险计划 / 险种保障明细行',
        headers: ['险种计划明细行'],
        rows: planRows,
        source: 'vector',
      });
    }
  }

  // 3. Directory / TOC table
  if (sectionName.includes('目录')) {
    const tocRows: string[][] = [];
    for (const line of lines) {
      const m = line.match(/^([\u4e00-\u9fa5A-Za-z0-9（）()\s]+?)\s+(\d+页)$/);
      if (m) {
        tocRows.push([m[1].trim(), m[2]]);
      }
    }
    if (tocRows.length > 0) {
      tables.push({
        id: `P${pageNumber}-TBL-TOC`,
        title: '合同构成目录页数表',
        headers: ['文档章节', '页数'],
        rows: tocRows,
        source: 'vector',
      });
    }
  }

  // 4. Clauses & Product Manual age / policy-year payout ratio table
  if (
    sectionName.includes('条款') ||
    sectionName.includes('产品说明书') ||
    lines.some((ln) => ln.includes('给付比例') || ln.includes('保单年度'))
  ) {
    const ratioRows: string[][] = [];
    for (const line of lines) {
      const mPct = line.match(/^(.{3,28}?)\s+((?:1\d{2}|[1-9]\d)%)$/);
      if (mPct) {
        ratioRows.push([mPct[1].trim(), mPct[2]]);
        continue;
      }
      const mFormula = line.match(
        /^(第二个及以后各保单年度|第[二三四五六七八九十\d]+个?保单年度[^%]*?)\s+([（(]1\+[0-9.]+%[）)][（(][A-Za-z0-9\-+]+[）)].*)$/
      );
      if (mFormula) {
        ratioRows.push([mFormula[1].trim(), mFormula[2].trim()]);
      }
    }
    if (ratioRows.length > 0) {
      tables.push({
        id: `P${pageNumber}-TBL-RATIO`,
        title: '给付比例对照表',
        headers: ['区间 / 保单年度', '对应给付比例'],
        rows: ratioRows,
        source: 'vector',
      });
    }
  }

  // 5. Product Manual benefit illustration table (policy year + age + multi-column amounts)
  if (
    sectionName.includes('产品说明书') ||
    lines.some((ln) => ln.includes('保单年度末') && (ln.includes('累计保险费') || ln.includes('现金价值')))
  ) {
    const benefitRows: string[][] = [];
    for (const line of lines) {
      const tokens = line.trim().split(/\s+/);
      if (
        tokens.length >= 5 &&
        tokens.length <= 8 &&
        /^\d{1,3}$/.test(tokens[0]) &&
        /^\d{1,3}$/.test(tokens[1]) &&
        tokens.slice(2).every((tok) => /^(?:\d{1,3}(?:,\d{3})*(?:\.\d{1,2})?|\d+(?:\.\d{1,2})?|-|—)$/.test(tok))
      ) {
        benefitRows.push(tokens);
      }
    }
    if (benefitRows.length > 0) {
      const colCount = benefitRows[0].length;
      const headers =
        colCount === 6
          ? ['保单年度末', '保单年度末年龄', '当年保险费', '累计保险费', '身故或全残保险金', '退保金（现金价值）']
          : Array.from({ length: colCount }, (_, i) => `列 ${i + 1}`);
      tables.push({
        id: `P${pageNumber}-TBL-BENEFIT`,
        title: '保单利益演示表',
        headers,
        rows: benefitRows,
        source: 'vector',
      });
    }
  }

  return tables;
}

export function visualsFromPlacedImages(
  pageNumber: number,
  images: PlacedPdfImage[] | undefined
): PageVisualElement[] {
  if (!images?.length) return [];
  const accepted: PlacedPdfImage[] = [];
  const visuals: PageVisualElement[] = [];
  for (const image of images) {
    const duplicate = accepted.some(
      (previous) =>
        Math.abs(previous.x - image.x) <= 8 &&
        Math.abs(previous.y - image.y) <= 8 &&
        Math.abs(previous.w - image.w) <= 8 &&
        Math.abs(previous.h - image.h) <= 8
    );
    if (duplicate) continue;
    accepted.push(image);
    const id = `P${pageNumber}-MARK-${visuals.length + 1}`;
    if (image.kind === 'qr') {
      visuals.push({
        id,
        type: 'QR_CODE',
        label: '二维码',
        detail: image.text
          ? `解码内容：${image.text}`
          : '二维码未能解码，未对图案做文字识别',
        source: 'vector',
      });
    } else if (image.kind === 'seal') {
      visuals.push({
        id,
        type: 'SEAL',
        label: '圆形印章',
        detail:
          '已确认印章位置。不把章面识别成汉字，是否为合同专用章需人工确认。',
        source: 'vector',
      });
    } else if (image.kind === 'signature') {
      visuals.push({
        id,
        type: 'SIGNATURE',
        label: '手写签名',
        detail: '已确认签名位置，不把笔迹识别成汉字。',
        source: 'vector',
      });
    } else {
      visuals.push({
        id,
        type: 'LOGO',
        label: '图形标志',
        detail: '版式图形，不作为正文。',
        source: 'vector',
      });
    }
  }
  return visuals;
}

/**
 * Extracts checkboxes, barcode/QR candidates, and embedded visual element markers
 */
function extractVisualElements(
  lines: string[],
  cleanText: string,
  sectionName: string,
  pageNumber: number,
  hasEmbeddedImages: boolean,
  imageOpCount: number,
  placedImages?: PlacedPdfImage[]
): PageVisualElement[] {
  const visuals: PageVisualElement[] = [];

  // Checkboxes: "✓男", "☑身份证", "□长期", or Wingdings2 "R身份证" / "R年交"
  const normalizedCbText = cleanText.replace(
    /(?<![A-Za-z0-9])R(?=\s*(?:身份证|护照|军官证|户口簿|出生医学证明|其他|男|女|已婚|未婚|离异|丧偶|本人|配偶|父母|子女|同投保人|一次交清|趸交|年交|半年交|季交|月交|银行自动转账|柜面代收|是|否|工资|私营|务农|累积生息|现金领取|交清增额|转入万能账户|一次性领取|分期领取|年领|月领|被保险人年满|犹豫期满后次日|长期))/g,
    '✓'
  );
  const cbMatches = Array.from(
    normalizedCbText.matchAll(/([✓✔☑□■])\s*([\u4e00-\u9fa5A-Za-z0-9（()）]{1,18})/g)
  );
  const seenCb = new Set<string>();
  for (const m of cbMatches) {
    const checked = m[1] !== '□';
    const label = m[2].trim();
    const key = `${checked}:${label}`;
    if (seenCb.has(key)) continue;
    seenCb.add(key);
    visuals.push({
      id: `P${pageNumber}-CB-${visuals.length + 1}`,
      type: 'CHECKBOX',
      label: `勾选框: ${label}`,
      detail: checked ? `已勾选 (${m[1]})` : '未勾选 (□)',
      checked,
      source: 'vector',
    });
  }

  // Watermarks detected in text layer
  if (/UAT\s*Only/i.test(cleanText)) {
    visuals.push({
      id: `P${pageNumber}-WM-1`,
      type: 'WATERMARK',
      label: '环境水印',
      detail: 'UAT Only 测试水印',
      source: 'vector',
    });
  }

  const placedVisuals = visualsFromPlacedImages(pageNumber, placedImages);
  const placedQr = placedVisuals.some((item) => item.type === 'QR_CODE');

  // Barcode / verification URL hints. A decoded QR replaces this placeholder.
  if (!placedQr && /保单验真|二维码|微信扫/.test(cleanText)) {
    visuals.push({
      id: `P${pageNumber}-QR-1`,
      type: 'QR_CODE',
      label: '核验/服务二维码区域',
      detail: '文本层包含二维码导引文字，图案由解码器读取，不做文字识别',
      source: 'vector',
    });
  }

  if (placedImages) {
    visuals.push(...placedVisuals);
  } else if (sectionName.includes('扉页') && hasEmbeddedImages) {
    visuals.push({
      id: `P${pageNumber}-SEAL-CAND`,
      type: 'SEAL',
      label: '合同专用章 / 总经理签章图像',
      detail: `检测到 ${imageOpCount} 个嵌入图像对象（含印章/签字/二维码）。印章只确认位置，二维码由解码器读取。`,
      source: 'vector',
    });
  } else if (hasEmbeddedImages && imageOpCount > 0 && visuals.length === 0) {
    visuals.push({
      id: `P${pageNumber}-IMG-CAND`,
      type: 'LOGO',
      label: '嵌入图像 / 图形对象',
      detail: `检测到 ${imageOpCount} 个图像渲染指令，可通过 AI Vision 识别图像内全部文本与元素`,
      source: 'vector',
    });
  }

  // Explicit barcode number on application page
  for (const line of lines) {
    if (/^\d{14,18}$/.test(line.trim()) && sectionName.includes('投保单')) {
      visuals.push({
        id: `P${pageNumber}-BAR-1`,
        type: 'BARCODE',
        label: '投保单条形码编号',
        detail: line.trim(),
        source: 'vector',
      });
    }
  }

  return visuals;
}

/**
 * Deterministically builds comparable page elements from PDF.js vector extraction.
 * Flags image-heavy / image-only pages (`needsVisionOcr = true`) so the backend
 * Vision OCR guarantees 100% of every page is recognized.
 */
export function extractPageElementsFromVector(
  page: PdfPageData
): PageComparableElements {
  const sanitizedLines = page.lines
    .map((l) => sanitizePdfText(l))
    .filter((l) => l.length > 0);
  const cleanText = sanitizedLines.join('\n');
  const hasEmbeddedImages = Boolean(page.hasEmbeddedImages);
  const imageOpCount = page.imageOpCount ?? 0;

  const { sectionName, pageCode } = classifyPageSection(
    page.pageNumber,
    cleanText,
    hasEmbeddedImages
  );

  const headings: string[] = [];
  for (const l of sanitizedLines) {
    if (
      l.length >= 2 &&
      l.length <= 42 &&
      (/(?:^第[一二三四五六七八九十\d]+[条章节])|(?:^\d+\.\d+\s+[\u4e00-\u9fa5])|(?:^(?:保险合同|公司简介|个人保险合同|目录|保险单|现金价值表|个人人身保险投保单|投保须知|人身保险投保提示书|客户服务指南|理赔服务指南|保全服务指南|批注栏|客户须知))/.test(
        l
      ))
    ) {
      if (!headings.includes(l)) headings.push(l);
    }
  }

  const keyValues = extractKeyValuesFromLines(sanitizedLines, page.pageNumber, page.items);
  const tables = extractTablesFromLines(
    sanitizedLines,
    sectionName,
    page.pageNumber,
    page.items
  );
  const visualElements = extractVisualElements(
    sanitizedLines,
    cleanText,
    sectionName,
    page.pageNumber,
    hasEmbeddedImages,
    imageOpCount,
    page.placedImages
  );

  const paragraphs = sanitizedLines.filter(
    (l) => l.length > 28 && !headings.includes(l)
  );

  // Strip pure vertical margin sidebar lines when measuring body vector density
  const bodyLinesOnly = sanitizedLines.filter((l) => {
    const c = l.replace(/\s+/g, '');
    if (!c) return false;
    if (/^\d{1,2}\/\d{1,2}$/.test(c)) return false;
    if (/^(?:电子)?(?:投保单|保险单|现金价值表|客户服务指南|批注栏|目录)(?:\d{1,2}\/\d{1,2})?$/.test(c)) return false;
    if (/^\d{1,2}\/\d{1,2}(?:电子)?(?:投保单|保险单|现金价值表|客户服务指南|批注栏|目录)$/.test(c)) return false;
    if (c.length <= 2 && /^[\u4e00-\u9fa5.0-9]+$/.test(c)) return false;
    return true;
  });
  const bodyCharCount = bodyLinesOnly.join('').replace(/\s+/g, '').length;

  // Clean char count excluding whitespace
  const vectorCharCount = bodyCharCount;
  const uniqueLines = Array.from(new Set(sanitizedLines));
  const uniqueCompact = uniqueLines.join('').replace(/\s+/g, '');
  const repeatedOverlay =
    sanitizedLines.length >= 4 &&
    uniqueLines.length <= Math.max(2, Math.floor(sanitizedLines.length / 2)) &&
    uniqueCompact.length < 90;

  // 1) Image pages, broken font encodings, or a repeated watermark over a picture.
  const needsVisionOcr =
    vectorCharCount < 45 ||
    isUnreliableVectorText(cleanText) ||
    (repeatedOverlay && hasEmbeddedImages);

  // 2) Mixed vector + critical embedded images (seal/QR/signature pages like 扉页 or 投保单签名页)
  //    Exclude short-but-complete pure text pages like 合同目录 and 批注栏
  const isSparseCompleteTextPage =
    sectionName.includes('目录') || sectionName.includes('批注栏');
  const isHybridPending =
    !needsVisionOcr &&
    hasEmbeddedImages &&
    !isSparseCompleteTextPage &&
    (sectionName.includes('扉页') ||
      (sectionName.includes('投保单') && vectorCharCount < 220) ||
      vectorCharCount < 160);

  const recognitionMode: PageComparableElements['recognitionMode'] =
    needsVisionOcr
      ? 'PENDING_OCR'
      : isHybridPending
      ? 'SEAL_PAGE'
      : 'VECTOR_TEXT';

  const hasVisualSecurityElements =
    hasEmbeddedImages &&
    (sectionName.includes('扉页') ||
      sectionName.includes('投保单') ||
      sectionName.includes('服务指南') ||
      needsVisionOcr ||
      isHybridPending);

  return {
    pageNumber: page.pageNumber,
    sectionName,
    pageCode,
    recognitionMode,
    needsVisionOcr,
    hasVisualSecurityElements,
    hasEmbeddedImages,
    imageOpCount,
    vectorCharCount,
    headings,
    keyValues,
    tables,
    visualElements,
    paragraphs,
    fullText: cleanText,
  };
}

/**
 * Merges server-side AI Vision OCR structured result into the page's comparable elements,
 * guaranteeing that image-only & hybrid pages expose full comparable fields, tables,
 * seals, QR codes, barcodes, checkboxes, and paragraphs.
 */
export function mergeVisionOcrIntoPageElements(
  base: PageComparableElements,
  ocr: VisionPageRecognitionResult
): PageComparableElements {
  const vectorUnreliable = isUnreliableVectorText(base.fullText);
  const keepVectorText = !vectorUnreliable && base.vectorCharCount >= 60;
  const mergedKv: PageKeyValueElement[] = vectorUnreliable ? [] : [...base.keyValues];
  const existingKvKeys = new Set(
    mergedKv.map((kv) => `${normalizeKeyLabel(kv.label)}=${normalizeCompareValue(kv.value)}`)
  );

  if (!keepVectorText) {
    for (const item of ocr.keyValues || []) {
      const cleanLabel = item.label.trim();
      let cleanValue = item.value.trim() || '(空白)';
      if (BANK_ACCOUNT_LABEL_RE.test(cleanLabel)) {
        const normalizedBank = cleanBankAccountToken(cleanValue);
        if (normalizedBank) cleanValue = normalizedBank;
      }
      const k = `${normalizeKeyLabel(cleanLabel)}=${normalizeCompareValue(cleanValue)}`;
      if (!existingKvKeys.has(k) && cleanLabel) {
        existingKvKeys.add(k);
        mergedKv.push({
          id: `P${base.pageNumber}-OCR-KV-${mergedKv.length + 1}`,
          label: cleanLabel,
          value: cleanValue,
          category: item.category || inferCategory(cleanLabel).category,
          importance: item.importance || inferCategory(cleanLabel).importance,
          source: 'ocr',
        });
      }
    }
  }

  const mergedTables: PageTableElement[] = vectorUnreliable ? [] : [...base.tables];
  if (!keepVectorText) {
    for (const t of ocr.tables || []) {
      if (t.rows && t.rows.length > 0) {
        mergedTables.push({
          id: `P${base.pageNumber}-OCR-TBL-${mergedTables.length + 1}`,
          title: t.title || 'AI 识别表格',
          headers: t.headers || [],
          rows: t.rows,
          source: 'ocr',
        });
      }
    }
  }

  // Prefer detailed OCR visual elements over generic candidate placeholders
  const keptVectorVisuals = vectorUnreliable
    ? []
    : base.visualElements.filter((v) => !v.id.endsWith('-CAND'));
  const mergedVisuals: PageVisualElement[] = [...keptVectorVisuals];
  const existingVisKeys = new Set(
    mergedVisuals.map((v) => `${v.type}:${normalizeCompareValue(v.label)}`)
  );

  for (const v of ocr.visualElements || []) {
    const vk = `${v.type}:${normalizeCompareValue(v.label)}`;
    if (!existingVisKeys.has(vk)) {
      existingVisKeys.add(vk);
      mergedVisuals.push({
        id: `P${base.pageNumber}-OCR-VIS-${mergedVisuals.length + 1}`,
        type: v.type,
        label: v.label,
        detail: v.detail,
        checked: v.checked,
        source: 'ocr',
      });
    }
  }

  const mergedHeadings = Array.from(
    new Set([
      ...(vectorUnreliable ? [] : base.headings),
      ...(keepVectorText ? [] : (ocr.headings || []).filter(Boolean)),
    ])
  );

  const mergedParagraphs = vectorUnreliable
    ? ocr.paragraphs || []
    : keepVectorText
      ? base.paragraphs
      : base.paragraphs.length >= (ocr.paragraphs?.length || 0)
        ? base.paragraphs
        : ocr.paragraphs || base.paragraphs;

  const combinedFullText = keepVectorText
    ? base.fullText
    : ocr.fullText || base.fullText;

  const nextMode: PageComparableElements['recognitionMode'] =
    vectorUnreliable
      ? ocr.ocrEngineType === 'local-tesseract'
        ? 'LOCAL_OCR'
        : 'VISION_OCR'
      : base.vectorCharCount >= 60
      ? 'HYBRID'
      : ocr.ocrEngineType === 'local-tesseract'
        ? 'LOCAL_OCR'
        : 'VISION_OCR';

  return {
    ...base,
    sectionName:
      ocr.sectionName && ocr.sectionName.trim().length > 0
        ? ocr.sectionName
        : base.sectionName,
    pageCode: ocr.pageCode || base.pageCode,
    recognitionMode: nextMode,
    needsVisionOcr: false,
    headings: mergedHeadings,
    keyValues: mergedKv,
    tables: mergedTables,
    visualElements: mergedVisuals,
    paragraphs: mergedParagraphs,
    fullText: combinedFullText,
    ocrNote: ocr.ocrNote,
    providerUsed: ocr.providerUsed,
    modelUsed: ocr.modelUsed,
    ocrEngineType: ocr.ocrEngineType,
  };
}

/**
 * Compares all structured elements of a single page across Old PDF, New PDF,
 * and optional XML ground truth.
 */
export function comparePageElements(
  pageNumber: number,
  oldEl?: PageComparableElements,
  newEl?: PageComparableElements,
  parsedXml?: ParsedXmlDataset
): PageComparisonSummary {
  const sectionName =
    oldEl?.sectionName || newEl?.sectionName || `第 ${pageNumber} 页`;
  const oldMode = oldEl?.recognitionMode || 'PENDING_OCR';
  const newMode = newEl?.recognitionMode || 'PENDING_OCR';

  const diffs: PageElementDiffItem[] = [];
  let comparableCount = 0;

  if (!oldEl && !newEl) {
    return {
      pageNumber,
      sectionName,
      oldMode,
      newMode,
      comparableCount: 0,
      diffCount: 0,
      blockerCount: 0,
      diffs: [],
    };
  }

  // XML ground truth lookup map for critical policy fields
  const xmlLookup = new Map<string, string>();
  if (parsedXml) {
    xmlLookup.set('保险合同编号', parsedXml.lcCont.contNo);
    xmlLookup.set('保单合同号', parsedXml.lcCont.contNo);
    xmlLookup.set('投保单号', parsedXml.lcCont.prtNo);
    xmlLookup.set('投保单印刷号', parsedXml.lcCont.prtNo);
    xmlLookup.set('投保人姓名', parsedXml.lcCont.appntName);
    xmlLookup.set('被保险人姓名', parsedXml.lcInsured.insuredName);
    xmlLookup.set('合同生效日', parsedXml.lcCont.cValiDate);
    xmlLookup.set('每期保险费', parsedXml.lcPol.prem);
    xmlLookup.set('基本保险金额', parsedXml.lcPol.amnt);
    xmlLookup.set('首期保险费合计', parsedXml.lcCont.shiftPremAndPrem);
    xmlLookup.set('邮编', parsedXml.lcCont.appntZipCode);
    xmlLookup.set('邮政编码', parsedXml.lcCont.appntZipCode);
  }

  const findXmlTruth = (label: string): string | undefined => {
    const norm = normalizeKeyLabel(label);
    for (const [k, v] of xmlLookup.entries()) {
      if (norm.includes(k) || k.includes(norm)) return v;
    }
    return undefined;
  };

  // Single-side mode: report extracted comparable element count cleanly without false diff alerts
  if (!oldEl || !newEl) {
    const active = (oldEl || newEl)!;
    comparableCount =
      active.keyValues.length +
      active.tables.reduce((acc, t) => acc + t.rows.length, 0) +
      active.visualElements.length;

    return {
      pageNumber,
      sectionName,
      oldMode,
      newMode,
      comparableCount,
      diffCount: 0,
      blockerCount: 0,
      diffs: [],
      oldElements: oldEl,
      newElements: newEl,
    };
  }

  // Image-only / pending-OCR asymmetry guard: do not emit false missing-field diffs when one side has no vector body text yet
  if (oldEl.needsVisionOcr || newEl.needsVisionOcr) {
    return {
      pageNumber,
      sectionName,
      oldMode,
      newMode,
      comparableCount: 0,
      diffCount: 0,
      blockerCount: 0,
      diffs: [],
      oldElements: oldEl,
      newElements: newEl,
    };
  }

  // Two-sided full element comparison (Old PDF vs New PDF)
  // 1. Key-Value pairs
  const oldKvMap = new Map<string, PageKeyValueElement>();
  oldEl.keyValues.forEach((kv) => oldKvMap.set(normalizeKeyLabel(kv.label), kv));
  const newKvMap = new Map<string, PageKeyValueElement>();
  newEl.keyValues.forEach((kv) => newKvMap.set(normalizeKeyLabel(kv.label), kv));

  const allKvKeys = Array.from(
    new Set([...oldKvMap.keys(), ...newKvMap.keys()])
  );
  comparableCount += allKvKeys.length;

  for (const key of allKvKeys) {
    const o = oldKvMap.get(key);
    const n = newKvMap.get(key);
    const label = o?.label || n?.label || key;
    const oldVal = o?.value ?? '(缺失)';
    const newVal = n?.value ?? '(缺失)';
    if (canonicalizeKvCompareValue(label, oldVal) !== canonicalizeKvCompareValue(label, newVal)) {
      const importance = o?.importance || n?.importance || 'standard';
      const sev: DiffSeverity =
        importance === 'critical' ? 'blocker' : 'major';
      diffs.push({
        id: `P${pageNumber}-DIFF-${diffs.length + 1}`,
        pageNumber,
        sectionName,
        category: 'KEY_VALUE_DIFF',
        elementLabel: label,
        oldValue: oldVal,
        newValue: newVal,
        xmlValue: findXmlTruth(label),
        severity: sev,
        note:
          newVal === '(缺失)' || newVal === '(空白)'
            ? `目标文档第${pageNumber}页字段「${label}」缺失或为空，基准文档为 "${oldVal}"`
            : `第${pageNumber}页字段「${label}」双版不一致：基准="${oldVal}"，目标="${newVal}"`,
      });
    }
  }

  // 2. Tables cell-by-cell comparison
  const maxTables = Math.max(oldEl.tables.length, newEl.tables.length);
  for (let ti = 0; ti < maxTables; ti++) {
    const ot = oldEl.tables[ti];
    const nt = newEl.tables[ti];
    const title = ot?.title || nt?.title || `表格 #${ti + 1}`;
    const oRows = ot?.rows || [];
    const nRows = nt?.rows || [];
    const maxR = Math.max(oRows.length, nRows.length);
    comparableCount += maxR;

    for (let r = 0; r < maxR; r++) {
      const oRowStr = (oRows[r] || []).join(' | ');
      const nRowStr = (nRows[r] || []).join(' | ');
      if (normalizeCompareValue(oRowStr) !== normalizeCompareValue(nRowStr)) {
        diffs.push({
          id: `P${pageNumber}-DIFF-${diffs.length + 1}`,
          pageNumber,
          sectionName,
          category: 'TABLE_CELL_DIFF',
          elementLabel: `${title} · 第${r + 1}行`,
          oldValue: oRowStr || '(空行)',
          newValue: nRowStr || '(空行)',
          severity: sectionName.includes('现金价值') || sectionName.includes('保险单')
            ? 'blocker'
            : 'major',
          note: `表格「${title}」第 ${r + 1} 行单元格内容不一致`,
        });
      }
    }
  }

  // 3. Visual Elements & Checkboxes
  const oldVisMap = new Map<string, PageVisualElement>();
  oldEl.visualElements.forEach((v) =>
    oldVisMap.set(`${v.type}:${normalizeKeyLabel(v.label)}`, v)
  );
  const newVisMap = new Map<string, PageVisualElement>();
  newEl.visualElements.forEach((v) =>
    newVisMap.set(`${v.type}:${normalizeKeyLabel(v.label)}`, v)
  );
  const allVisKeys = Array.from(
    new Set([...oldVisMap.keys(), ...newVisMap.keys()])
  );
  comparableCount += allVisKeys.length;

  for (const vk of allVisKeys) {
    const ov = oldVisMap.get(vk);
    const nv = newVisMap.get(vk);
    const label = ov?.label || nv?.label || vk;
    const isCheckbox = (ov?.type || nv?.type) === 'CHECKBOX';

    if (isCheckbox) {
      if (ov?.checked !== nv?.checked) {
        diffs.push({
          id: `P${pageNumber}-DIFF-${diffs.length + 1}`,
          pageNumber,
          sectionName,
          category: 'CHECKBOX_STATE_DIFF',
          elementLabel: label,
          oldValue: ov ? ov.detail : '(未检出)',
          newValue: nv ? nv.detail : '(未检出)',
          severity: 'major',
          note: `勾选框状态不一致：旧=${ov?.detail || '无'}，新=${nv?.detail || '无'}`,
        });
      }
    } else if (!ov || !nv || normalizeCompareValue(ov.detail) !== normalizeCompareValue(nv.detail)) {
      diffs.push({
        id: `P${pageNumber}-DIFF-${diffs.length + 1}`,
        pageNumber,
        sectionName,
        category: 'VISUAL_ELEMENT_DIFF',
        elementLabel: label,
        oldValue: ov?.detail || '(缺失)',
        newValue: nv?.detail || '(缺失)',
        severity: (ov?.type || nv?.type) === 'SEAL' ? 'blocker' : 'minor',
        note: `视觉元素「${label}」在双版页面存在差异`,
      });
    }
  }

  // 4. Page code & paragraph text diffs (when not already captured in KV/tables)
  if (
    oldEl.pageCode &&
    newEl.pageCode &&
    oldEl.pageCode !== newEl.pageCode
  ) {
    comparableCount += 1;
    diffs.push({
      id: `P${pageNumber}-DIFF-${diffs.length + 1}`,
      pageNumber,
      sectionName,
      category: 'TEXT_CLAUSE_DIFF',
      elementLabel: '分节页码角标',
      oldValue: oldEl.pageCode,
      newValue: newEl.pageCode,
      severity: 'minor',
      note: `分节页码标示不一致（旧=${oldEl.pageCode}，新=${newEl.pageCode}），可能存在分页偏移`,
    });
  }

  return {
    pageNumber,
    sectionName,
    oldMode,
    newMode,
    comparableCount,
    diffCount: diffs.length,
    blockerCount: diffs.filter((d) => d.severity === 'blocker').length,
    diffs,
    oldElements: oldEl,
    newElements: newEl,
  };
}

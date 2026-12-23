import {
  ContractFieldDiff,
  DiffCategory,
  DiffSeverity,
  PageLineDiff,
  ParsedXmlDataset,
  PdfPageData,
  PdfTextItem,
  ThreeWayFieldCheck,
  ThreeWayStatus,
} from '../types/contract';
import { extractXmlTag } from './diffEngine';
import {
  extractBankAccountFromItems,
  extractBankAccountFromLines,
  extractStackedRiskPlansFromItems,
  extractStackedRiskPlansFromLines,
  hasExplicitCoverRiskLabel,
  isDemoIllustrationPageText,
  isPersonalContractPageText,
  sanitizePdfText,
} from './pageElements';

/**
 * Decodes an XML ArrayBuffer respecting encoding="GB2312" / "GBK" / "UTF-8"
 */
export function decodeXmlBuffer(buffer: ArrayBuffer): string {
  const utf8Head = new TextDecoder('utf-8', { fatal: false }).decode(
    buffer.slice(0, 256)
  );
  const encMatch = utf8Head.match(/encoding=["']([^"']+)["']/i);
  const declared = encMatch ? encMatch[1].toLowerCase() : 'utf-8';

  if (
    declared.includes('gb2312') ||
    declared.includes('gbk') ||
    declared.includes('gb18030')
  ) {
    try {
      return new TextDecoder('gb18030').decode(buffer);
    } catch {
      // fallback to utf-8
    }
  }
  return new TextDecoder('utf-8').decode(buffer);
}

function rowStats(row: PdfTextItem[]): {
  text: string;
  minX: number;
  maxX: number;
  avgY: number;
  maxH: number;
} {
  let minX = Infinity;
  let maxX = -Infinity;
  let sumY = 0;
  let maxH = 0;
  const parts: string[] = [];
  for (const it of row) {
    const clean = sanitizePdfText(it.str);
    if (clean) parts.push(clean);
    const w = it.width || clean.length * 8;
    if (it.x < minX) minX = it.x;
    if (it.x + w > maxX) maxX = it.x + w;
    sumY += it.y;
    const h = Math.abs(it.height || 0);
    if (h > maxH) maxH = h;
  }
  return {
    text: parts.join(''),
    minX,
    maxX,
    avgY: row.length > 0 ? sumY / row.length : 0,
    maxH,
  };
}

function canMergeInlineScriptRow(
  scriptRow: PdfTextItem[],
  baseRow: PdfTextItem[],
  direction: 'super' | 'sub'
): boolean {
  const s = rowStats(scriptRow);
  const b = rowStats(baseRow);
  if (!s.text || !b.text || s.text.length > 16) return false;
  if (b.maxH < 6 || s.maxH <= 0 || s.maxH > 0.85 * b.maxH) return false;
  // PDF.js Y grows upward: superscript has higher Y than base; subscript has lower Y.
  const dy = direction === 'super' ? s.avgY - b.avgY : b.avgY - s.avgY;
  const maxDy = direction === 'super' ? Math.max(10, b.maxH * 0.95) : Math.max(8, b.maxH * 0.75);
  if (dy <= 0 || dy > maxDy) return false;

  const sWidth = Math.max(1, s.maxX - s.minX);
  const maxGapX = Math.max(16, b.maxH * 1.6);
  // Require horizontal adjacency to at least one item in baseRow (without sitting centered over a wide item)
  return baseRow.some((item) => {
    const clean = sanitizePdfText(item.str);
    if (!clean) return false;
    const itemEnd = item.x + (item.width || clean.length * 8);
    if (s.minX < item.x - 2 || s.minX > itemEnd + maxGapX) return false;
    const overlap = Math.max(0, Math.min(s.maxX, itemEnd) - Math.max(s.minX, item.x));
    if (overlap > 0.65 * sWidth && s.maxX < itemEnd - 2) return false;
    return true;
  });
}

/**
 * Groups raw PDF.js text items into reading-order lines based on Y coordinates,
 * merging inline superscript/subscript fragments (e.g. `(1+3.0%)(n-1)`) and
 * deduplicating overlapping multi-stroke items rendered by PDF print engines.
 */
export function groupPdfItemsIntoLines(items: PdfTextItem[]): string[] {
  if (!items || items.length === 0) return [];

  const filtered = items.filter((it) => sanitizePdfText(it.str).length > 0);
  // Sort by Y descending (PDF coordinates start at bottom-left), then X ascending
  const sorted = [...filtered].sort((a, b) => {
    if (Math.abs(a.y - b.y) > 4) {
      return b.y - a.y;
    }
    return a.x - b.x;
  });

  const rawRows: PdfTextItem[][] = [];
  for (const item of sorted) {
    const lastRow = rawRows[rawRows.length - 1];
    if (lastRow && Math.abs(lastRow[0].y - item.y) <= 4.5) {
      lastRow.push(item);
    } else {
      rawRows.push([item]);
    }
  }

  // Merge standalone superscript rows (emitted just before base row) and subscript rows (just after base row)
  const rows: PdfTextItem[][] = [];
  for (let i = 0; i < rawRows.length; i += 1) {
    const cur = rawRows[i];
    if (i + 1 < rawRows.length && canMergeInlineScriptRow(cur, rawRows[i + 1], 'super')) {
      rows.push([...rawRows[i + 1], ...cur]);
      i += 1;
      continue;
    }
    if (rows.length > 0 && canMergeInlineScriptRow(cur, rows[rows.length - 1], 'sub')) {
      rows[rows.length - 1] = [...rows[rows.length - 1], ...cur];
      continue;
    }
    rows.push(cur);
  }

  return rows
    .map((row) => {
      row.sort((a, b) => a.x - b.x);
      let line = '';
      let prevEnd = -1;
      let prevX = -9999;
      let prevNormStr = '';
      for (const item of row) {
        const cleanStr = sanitizePdfText(item.str);
        if (!cleanStr) continue;
        // Skip duplicate multi-stroke text drawn at the same or overlapping X position.
        // For single-character items (e.g. ID grid boxes spaced ~17pt apart), only dedupe
        // true faux-bold double-strikes drawn at virtually the same X coordinate (<= 2pt).
        const isMultiStrokeDup =
          cleanStr === prevNormStr &&
          (cleanStr.length === 1
            ? Math.abs(item.x - prevX) <= 2.0
            : Math.abs(item.x - prevX) <= 6.0 || item.x < prevEnd - 1);
        if (isMultiStrokeDup) {
          continue;
        }
        if (prevEnd >= 0 && item.x - prevEnd > 4) {
          line += ' ';
        }
        line += item.str;
        prevX = item.x;
        prevNormStr = cleanStr;
        prevEnd = Math.max(prevEnd, item.x + (item.width || cleanStr.length * 8));
      }
      return sanitizePdfText(line);
    })
    .filter((l) => l.length > 0);
}

function normalizeForMatch(val: string): string {
  return val.replace(/[\s\u00A0]+/g, '').trim();
}

interface FieldSpec {
  fieldKey: string;
  fieldLabel: string;
  xmlXPath: string;
  getXmlValue: (xml: ParsedXmlDataset, rawXml: string) => string;
  labelPatterns: RegExp[];
  valuePattern?: RegExp;
  fuzzyPrefixLen?: number;
  severity: DiffSeverity;
  category: DiffCategory;
  oldExpectedAlias?: (xmlVal: string) => string[];
}

const CORE_FIELD_SPECS: FieldSpec[] = [
  {
    fieldKey: 'ContNo',
    fieldLabel: '保单合同号',
    xmlXPath: '/DATASET/LCCont/ContNo',
    getXmlValue: (d) => d.lcCont.contNo,
    labelPatterns: [
      /保险合同编号[：:\s]*([A-Za-z0-9]{8,25})/,
      /保单合同[号编码]*[：:\s]*([A-Za-z0-9]{8,25})/,
      /合同编码[：:\s]*([A-Za-z0-9]{8,25})/,
      /(?<!投)保单号[：:\s]*([A-Za-z0-9]{8,25})/,
    ],
    fuzzyPrefixLen: 8,
    severity: 'blocker',
    category: 'XPATH_MAPPING_ERROR',
  },
  {
    fieldKey: 'PrtNo',
    fieldLabel: '投保单印刷号',
    xmlXPath: '/DATASET/LCCont/PrtNo',
    getXmlValue: (d) => d.lcCont.prtNo,
    labelPatterns: [
      /投保单印刷号[为：:\s]*([A-Za-z0-9]{8,25})/,
      /投保单号[：:\s]*([A-Za-z0-9]{8,25})/,
      /印刷[单]*号[：:\s]*([A-Za-z0-9]{8,25})/,
    ],
    fuzzyPrefixLen: 8,
    severity: 'major',
    category: 'XPATH_MAPPING_ERROR',
  },
  {
    fieldKey: 'AppntName',
    fieldLabel: '投保人姓名',
    xmlXPath: '/DATASET/LCCont/AppntName',
    getXmlValue: (d) => d.lcCont.appntName,
    labelPatterns: [
      /投保人姓名[：:\s]*([^\s（(]+?)(?=性别|证件|$)/,
      /投保人[：:\s]+([^\s（(]+?)(?=性别|证件|$)/,
    ],
    severity: 'blocker',
    category: 'XPATH_MAPPING_ERROR',
  },
  {
    fieldKey: 'AppntIDNo',
    fieldLabel: '投保人证件号码',
    xmlXPath: '/DATASET/LCCont/AppntIDNo',
    getXmlValue: (d) => d.lcCont.appntIDNo,
    labelPatterns: [
      /投保人[^\n]{0,45}证件(?:类型及)?号码[：:\s]*(?:身份证|护照)?\s*([0-9Xx*]{8,22})/,
      /证件(?:类型及)?号码[：:\s]*(?:身份证|护照)?\s*([0-9Xx*]{8,22})/,
      /证件号码\s+([0-9Xx*]{8,22})/,
    ],
    fuzzyPrefixLen: 6,
    severity: 'blocker',
    category: 'XPATH_MAPPING_ERROR',
  },
  {
    fieldKey: 'InsuredName',
    fieldLabel: '被保险人姓名',
    xmlXPath: '/DATASET/LCInsured/ROW/InsuredName',
    getXmlValue: (d) => d.lcInsured.insuredName,
    labelPatterns: [
      /被保险人姓名[：:\s]*([^\s(（]+?)(?=性别|证件|与投保人|$)/,
      /被保险人[：:\s]+([^\s(（]+?)(?=性别|证件|与投保人|$)/,
      /被保人[：:\s]+([^\s(（]+?)(?=性别|证件|与投保人|$)/,
    ],
    severity: 'blocker',
    category: 'XPATH_MAPPING_ERROR',
  },
  {
    fieldKey: 'InsuredIDNo',
    fieldLabel: '被保险人证件号码',
    xmlXPath: '/DATASET/LCInsured/ROW/InsuredIDNo',
    getXmlValue: (d) => d.lcInsured.insuredIDNo,
    labelPatterns: [
      /被保险人[^\n]{0,45}证件(?:类型及)?号码[：:\s]*(?:身份证|护照)?\s*([0-9Xx*]{8,22})/,
      /被保险人证件[：:\s]*(?:身份证|护照)?\s*([0-9Xx*]{8,22})/,
    ],
    fuzzyPrefixLen: 6,
    severity: 'blocker',
    category: 'XPATH_MAPPING_ERROR',
  },
  {
    fieldKey: 'InsuredIdTypeValidDate',
    fieldLabel: '被保险人证件有效期',
    xmlXPath: '/DATASET/LCInsured/ROW/InsuredIdTypeValidDate',
    getXmlValue: (_d, rawXml) =>
      extractXmlTag(extractXmlTag(rawXml, 'LCInsured'), 'InsuredIdTypeValidDate') ||
      '3000-01-01',
    labelPatterns: [
      /证件有效(?:期限|期|日期)?[：:\s]*(?:至\s*)?([0-9]{4}[-年/.][0-9]{1,2}[-月/.][0-9]{1,2}日?)/,
      /证件有效(?:期限|期|日期)?[：:\s]*(?:[✓✔☑√■●◆]\s*)?(长期有效|长期|永久有效|永久)(?=[\s。，、；|｜]|职业|联系|电话|性别|出生|国籍|$)/,
    ],
    severity: 'minor',
    category: 'ENUM_CONVERSION_ERROR',
    oldExpectedAlias: (v) => {
      const n = canonicalizeFieldValue('InsuredIdTypeValidDate', v);
      if (n === '长期' || n.startsWith('3000') || n.startsWith('9999')) {
        return ['长期', '长期有效', '3000-01-01', '9999-12-31', '9999-01-01'];
      }
      return [];
    },
  },
  {
    fieldKey: 'RiskName',
    fieldLabel: '主险产品名称',
    xmlXPath: '/DATASET/LCPol/ROW/RiskName',
    getXmlValue: (d) => d.lcPol.riskName,
    labelPatterns: [
      /投保险种[：:\s]+(?!投保人|被保险人|被保人|保险合同编号|保单号|基本|每期|保险期间)([^\s(（\d：:][^\s：:]{2,60})/,
      /主险产品[：:\s]+(?!投保人|被保险人|被保人|保险合同编号|保单号|基本|每期|保险期间)([^\s(（\d：:][^\s：:]{2,60})/,
      /险种名称[：:\s]+(?!基本|每期|保险期间|投保人|被保险人)([^\s(（\d：:][^\s：:]{2,60})/,
    ],
    severity: 'blocker',
    category: 'XPATH_MAPPING_ERROR',
  },
  {
    fieldKey: 'Amnt',
    fieldLabel: '基本保险金额',
    xmlXPath: '/DATASET/LCPol/ROW/Amnt',
    getXmlValue: (d) => d.lcPol.amnt,
    labelPatterns: [
      /基本保险金额(?:[（(][^）)]*[）)])?[：:]\s*([A-Za-z¥￥]*[0-9,]+\.[0-9]{2}|[A-Za-z¥￥0-9,.]+)/,
    ],
    severity: 'blocker',
    category: 'FORMAT_TRUNCATION',
    oldExpectedAlias: (v) => {
      const m = v.match(/([0-9,]+\.\d{2})/);
      if (!m) return [];
      const rawNum = m[1].replace(/,/g, '');
      return [`RMB${rawNum}`, rawNum, `¥${rawNum}`, `￥${rawNum}`];
    },
  },
  {
    fieldKey: 'PayYears',
    fieldLabel: '交费期间',
    xmlXPath: '/DATASET/LCPol/ROW/PayYears',
    getXmlValue: (d) => d.lcPol.payYears,
    labelPatterns: [
      /交费(?:期间|年期)[：:]\s*([^\s(（]+)/,
      /交费(?:期间|年期)\s+(一次交清|趸交|[0-9]{1,2}年|至[0-9]{1,3}周?岁|—————————)/,
    ],
    severity: 'blocker',
    category: 'XPATH_MAPPING_ERROR',
  },
  {
    fieldKey: 'ShiftPremAndPrem',
    fieldLabel: '首期保险费合计 (含大写)',
    xmlXPath: '/DATASET/LCCont/ShiftPremAndPrem',
    getXmlValue: (d) => d.lcCont.shiftPremAndPrem,
    labelPatterns: [
      /首期保险费合计(?:[（(][^）)]*[）)])?[：:]\s*(.+?)(?=\s{2,}|红利领取|满期保险金|特别约定|银行代理|★|\n|$)/,
      /首期总保费[：:]\s*([¥￥0-9,.]+(?:\s*元)?)/,
    ],
    severity: 'major',
    category: 'FORMAT_TRUNCATION',
    oldExpectedAlias: (v) => [v.replace(/[（）()]/g, '')],
  },
  {
    fieldKey: 'CValiDate',
    fieldLabel: '合同生效日期',
    xmlXPath: '/DATASET/LCCont/CValiDate',
    getXmlValue: (d) => d.lcCont.cValiDate,
    labelPatterns: [
      /合同生效日[期]?[：:\s]*([0-9]{4}年[0-9]{1,2}月[0-9]{1,2}日[零时]*)/,
      /生效日[期]?[：:\s]*([0-9]{4}年[0-9]{1,2}月[0-9]{1,2}日[零时]*)/,
    ],
    severity: 'major',
    category: 'FORMAT_TRUNCATION',
  },
  {
    fieldKey: 'PayIntv',
    fieldLabel: '交费方式',
    xmlXPath: '/DATASET/LCCont/PayIntv',
    getXmlValue: (d) => d.lcCont.payIntv,
    labelPatterns: [
      /(?:交费|缴费)(?:频率|方式)[：:\s]*(?:[□☐○▢][\u4e00-\u9fa5]+\s*)*(?:[✓✔☑√■●◆R]\s*)?(一次交清|一次性交清|一次性缴清|一次缴清|一次性交纳|一次交纳|趸交|趸缴|半年交|半年缴|按半年交纳?|年交|年缴|按年交纳?|按年缴纳|季交|季缴|按季交纳?|月交|月缴|按月交纳?|不定期交纳?)(?=[\s□☐○▢。，、；|｜]|$)/,
    ],
    severity: 'blocker',
    category: 'ENUM_CONVERSION_ERROR',
    oldExpectedAlias: (v) => {
      const n = canonicalizeFieldValue('PayIntv', v);
      if (n === '一次交清') {
        return ['一次交清', '趸交', '一次缴清', '一次性交清', '一次性交纳', '趸缴'];
      }
      if (n === '年交') {
        return ['年交', '年缴', '按年交', '按年交纳', '按年缴纳', '每年交'];
      }
      if (n === '半年交') {
        return ['半年交', '半年缴', '按半年交', '按半年交纳'];
      }
      if (n === '季交') {
        return ['季交', '季缴', '按季交', '按季交纳'];
      }
      if (n === '月交') {
        return ['月交', '月缴', '按月交', '按月交纳'];
      }
      return [];
    },
  },
  {
    fieldKey: 'Years',
    fieldLabel: '保险期间',
    xmlXPath: '/DATASET/LCPol/ROW/Years',
    getXmlValue: (d) => d.lcPol.years,
    labelPatterns: [
      /(?:保险期间|保障期间)[：:]\s*(被保险人终身|保至终身|至被保险人终身|至终身|保终身|终身|终生|[0-9]{4}[-年/.][0-9]{1,2}[-月/.][0-9]{1,2}日?[零时起\s]*[至\-—~到][0-9]{4}[-年/.][0-9]{1,2}[-月/.][0-9]{1,2}日?(?:二十四时止|24时止|零时止)?|至被保险人年满\s*[0-9一二三四五六七八九十]{1,3}\s*周?岁[^\s。，；]*|保?至(?:被保险人)?\s*[0-9一二三四五六七八九十]{1,3}\s*周?岁[^\s。，；]*|[0-9]{1,3}\s*年期?|[一二三四五六七八九十]{1,3}年期?|[0-9]{1,4}\s*[天日])(?=[\s。，、；|｜]|$)/,
    ],
    severity: 'blocker',
    category: 'XPATH_MAPPING_ERROR',
    oldExpectedAlias: (v) => {
      const n = canonicalizeFieldValue('Years', v);
      if (n === '终身') {
        return ['终身', '被保险人终身', '保至终身', '至终身', '至被保险人终身', '终生'];
      }
      const ageM = n.match(/^至(\d{1,3})周岁$/);
      if (ageM) {
        const age = ageM[1];
        return [`至${age}周岁`, `至${age}岁`, `保至${age}周岁`, `至被保险人年满${age}周岁`];
      }
      const yrM = n.match(/^(\d{1,3})年$/);
      if (yrM) {
        return [`${yrM[1]}年`, `${yrM[1]}年期`];
      }
      return [];
    },
  },
  {
    fieldKey: 'AppntBankAccNo',
    fieldLabel: '银行账号',
    xmlXPath: '/DATASET/LCCont/AppntBankAccNo',
    getXmlValue: (d) => d.lcCont.appntBankAccNo,
    labelPatterns: [
      /(?:银行账号|银行卡号|扣款账号|转账账号|交费账号|缴费账号|账户账号)[：:\s]*([0-9*]{8,30})/,
      /账号[：:\s]*([0-9*]{8,30})/,
    ],
    fuzzyPrefixLen: 6,
    severity: 'blocker',
    category: 'XPATH_MAPPING_ERROR',
  },
  {
    fieldKey: 'BnfNames',
    fieldLabel: '身故受益人',
    xmlXPath: '/DATASET/LCBnf/ROW/BnfName',
    getXmlValue: (_d, rawXml) => {
      const names: string[] = [];
      const re = /<BnfName>([\s\S]*?)<\/BnfName>/gi;
      let match: RegExpExecArray | null;
      while ((match = re.exec(rawXml)) !== null) {
        const name = match[1].trim();
        if (name && !names.includes(name)) names.push(name);
      }
      return names.join('、');
    },
    labelPatterns: [
      /身故(?:保险金)?受益人[：:]\s*(法定(?:受益人|继承人)?|同被保险人|[\u4e00-\u9fa5·•]{2,8}(?:[、,，]\s*[\u4e00-\u9fa5·•]{2,8})*)/,
    ],
    severity: 'blocker',
    category: 'XPATH_MAPPING_ERROR',
    oldExpectedAlias: (v) => {
      const n = canonicalizeFieldValue('BnfNames', v);
      if (n === '法定') {
        return ['法定', '法定受益人', '法定继承人', '按法定', '按法定顺序'];
      }
      return [];
    },
  },
];

function isPlaceholderExtractedValue(val: string): boolean {
  const compact = val.replace(/\s+/g, '');
  if (!compact) return true;
  if (/本栏以下空白|以下空白|^[(（]?空白[)）]?$/.test(compact)) return true;
  return false;
}

function isHighEntropyToken(val: string): boolean {
  if (!val) return false;
  // Numbers/dates/IDs with >=3 digits or long strings >= 8 chars (avoids false positives on generic words like "一次交清" or "长期")
  return /\d{3,}/.test(val) || val.length >= 8;
}

function parseChineseSmallInt(raw: string): number | null {
  const s = raw.trim();
  if (/^\d+$/.test(s)) return parseInt(s, 10);
  const digits: Record<string, number> = {
    零: 0,
    一: 1,
    二: 2,
    两: 2,
    三: 3,
    四: 4,
    五: 5,
    六: 6,
    七: 7,
    八: 8,
    九: 9,
  };
  if (s === '十') return 10;
  if (s.length === 1 && s in digits) return digits[s];
  const m = s.match(/^([一二两三四五六七八九])?十([一二三四五六七八九])?$/);
  if (m) {
    const tens = m[1] ? digits[m[1]] : 1;
    const ones = m[2] ? digits[m[2]] : 0;
    return tens * 10 + ones;
  }
  return null;
}

function normalizeIsoDateToken(raw: string): string | null {
  const compact = raw
    .replace(/\s+/g, '')
    .replace(/^(?:自|有效期?至|截止至?|至)/, '')
    .replace(/(?:零时起?|二十四时止?|24时止?|起|止)$/, '');
  const m = compact.match(/^([0-9]{4})[-年/.]([0-9]{1,2})[-月/.]([0-9]{1,2})日?$/);
  if (m) {
    const year = parseInt(m[1], 10);
    const month = parseInt(m[2], 10);
    const day = parseInt(m[3], 10);
    if (year >= 1900 && year <= 9999 && month >= 1 && month <= 12 && day >= 1 && day <= 31) {
      return `${m[1]}-${String(month).padStart(2, '0')}-${String(day).padStart(2, '0')}`;
    }
  }
  const m8 = compact.match(/^([0-9]{4})(0[1-9]|1[0-2])(0[1-9]|[12][0-9]|3[01])$/);
  if (m8) {
    const year = parseInt(m8[1], 10);
    if (year >= 1900 && year <= 9999) {
      return `${m8[1]}-${m8[2]}-${m8[3]}`;
    }
  }
  return null;
}

function canonicalizeFieldValue(fieldKey: string, val: string): string {
  const norm = normalizeForMatch(val).replace(/[。，、；.,;]+$/, '');
  if (!norm) return '';
  if (fieldKey === 'RiskName') {
    return norm
      .replace(/^[《〈]+|[》〉]+$/g, '')
      .replace(/\(/g, '（')
      .replace(/\)/g, '）')
      .replace(/,/g, '，');
  }
  if (fieldKey === 'AppntBankAccNo') {
    return norm.replace(/[-—–|｜·•]/g, '');
  }
  if (fieldKey === 'Amnt') {
    const m = norm.match(/([0-9,]+\.\d{2})/);
    if (m) return m[1].replace(/,/g, '');
  }
  if (fieldKey === 'ShiftPremAndPrem') {
    const m = norm.match(/([0-9,]+\.\d{2})/);
    if (m) return m[1].replace(/,/g, '');
  }
  if (fieldKey === 'PayIntv') {
    if (
      [
        '一次交清',
        '趸交',
        '趸缴',
        '一次缴清',
        '一次性交清',
        '一次性缴清',
        '一次性交纳',
        '一次性缴纳',
        '一次交纳',
        '0',
      ].includes(norm)
    ) {
      return '一次交清';
    }
    if (
      ['年交', '年缴', '按年交', '按年交纳', '按年缴纳', '每年交', '每年交纳', '12'].includes(norm)
    ) {
      return '年交';
    }
    if (['半年交', '半年缴', '按半年交', '按半年交纳', '每半年交', '6'].includes(norm)) {
      return '半年交';
    }
    if (['季交', '季缴', '按季交', '按季交纳', '每季交', '3'].includes(norm)) {
      return '季交';
    }
    if (['月交', '月缴', '按月交', '按月交纳', '每月交', '1'].includes(norm)) {
      return '月交';
    }
    if (['不定期交', '不定期交纳', '不定期', '-1'].includes(norm)) {
      return '不定期交';
    }
  }
  if (fieldKey === 'Years') {
    if (
      ['终身', '终生', '被保险人终身', '保至终身', '至终身', '至被保险人终身', '保终身'].includes(
        norm
      )
    ) {
      return '终身';
    }
    // Date range: e.g. 2026年03月01日零时起至2027年02月28日二十四时止 -> 2026-03-01至2027-02-28
    const rangeM = norm.match(
      /^自?([0-9]{4}[-年/.][0-9]{1,2}[-月/.][0-9]{1,2}日?)[零时起]*[至\-—~到]([0-9]{4}[-年/.][0-9]{1,2}[-月/.][0-9]{1,2}日?)[二十四24零时止]*$/
    );
    if (rangeM) {
      const startIso = normalizeIsoDateToken(rangeM[1]);
      const endIso = normalizeIsoDateToken(rangeM[2]);
      if (startIso && endIso) return `${startIso}至${endIso}`;
    }
    const ageM = norm.match(
      /^(?:保?至)?(?:被保险人)?(?:年满)?([0-9]{1,3}|[一二两三四五六七八九十]{1,3})周?岁(?:后的首个(?:保单|保险单?)周年日(?:零时)?)?$/
    );
    if (ageM) {
      const ageNum = parseChineseSmallInt(ageM[1]);
      if (ageNum !== null) return `至${ageNum}周岁`;
    }
    const yrM = norm.match(/^(?:保|满)?([0-9]{1,3}|[一二两三四五六七八九十]{1,3})年(?:期)?$/);
    if (yrM) {
      const yrNum = parseChineseSmallInt(yrM[1]);
      if (yrNum !== null) return `${yrNum}年`;
    }
    const dayM = norm.match(/^([0-9]{1,4})[天日]$/);
    if (dayM) {
      return `${parseInt(dayM[1], 10)}天`;
    }
  }
  if (fieldKey === 'PayYears') {
    if (['一次交清', '趸交', '趸缴', '一次缴清', '一次性交清', '一次性交纳'].includes(norm)) {
      return '一次交清';
    }
    const yrM = norm.match(/^([0-9]{1,2}|[一二两三四五六七八九十]{1,3})年(?:交|缴|期)?$/);
    if (yrM) {
      const yrNum = parseChineseSmallInt(yrM[1]);
      if (yrNum !== null) return `${yrNum}年`;
    }
    const ageM = norm.match(
      /^(?:交?至)?(?:被保险人)?(?:年满)?([0-9]{1,3}|[一二两三四五六七八九十]{1,3})周?岁$/
    );
    if (ageM) {
      const ageNum = parseChineseSmallInt(ageM[1]);
      if (ageNum !== null) return `至${ageNum}周岁`;
    }
  }
  if (fieldKey === 'InsuredIdTypeValidDate') {
    if (['长期', '长期有效', '永久', '永久有效'].includes(norm)) {
      return '长期';
    }
    // Date range: start至end or start至长期
    const rangeM = norm.match(
      /^([0-9]{4}[-年/.][0-9]{1,2}[-月/.][0-9]{1,2}日?|[0-9]{8})[至\-—~到](.+)$/
    );
    if (rangeM) {
      const right = rangeM[2];
      if (/^(?:长期有效|长期|永久有效|永久)$/.test(right)) return '长期';
      const endIso = normalizeIsoDateToken(right);
      if (endIso) return endIso;
    }
    const iso = normalizeIsoDateToken(norm);
    if (iso) return iso;
  }
  if (fieldKey === 'BnfNames') {
    if (
      /^(?:按)?法定(?:受益人|继承人|继承|顺序)?(?:[（(][^）)]*[）)])?$/.test(norm)
    ) {
      return '法定';
    }
    if (/^(?:同被保险人|被保险人本人|被保险人)$/.test(norm)) {
      return '被保险人';
    }
    const parts = val
      .replace(/[（(][^）)]*[）)]/g, '')
      .split(/[、,，;；/\s]+/)
      .map((s) => s.trim())
      .filter((s) => s.length > 0);
    if (parts.length > 0) {
      const uniqueSorted = Array.from(new Set(parts)).sort((a, b) => a.localeCompare(b, 'zh-Hans-CN'));
      return uniqueSorted.join('、');
    }
  }
  return norm;
}

/** PDF↔PDF（无 XML）时，判断两侧抽取值是否仅为字典/格式差异 */
function areSemanticallyEquivalent(
  fieldKey: string,
  leftRaw: string,
  rightRaw: string,
  aliasOf: (seed: string) => string[]
): boolean {
  const left = canonicalizeFieldValue(fieldKey, leftRaw);
  const right = canonicalizeFieldValue(fieldKey, rightRaw);
  if (!left || !right) return false;
  if (left === right) return true;
  const leftAliases = aliasOf(leftRaw).map((a) => canonicalizeFieldValue(fieldKey, a));
  const rightAliases = aliasOf(rightRaw).map((a) => canonicalizeFieldValue(fieldKey, a));
  return (
    leftAliases.includes(right) ||
    rightAliases.includes(left) ||
    leftAliases.some((a) => a && rightAliases.includes(a))
  );
}

/** Product guides enumerate options like "交费方式：一次交清、3年交、5年交…" or "保险期间：10年、20年、终身" — not the selected value. */
function isProductGuideOptionListText(text: string): boolean {
  const compact = text.replace(/\s+/g, '');
  if (!compact) return false;
  if (/^[一二三四五六七八九十]+、/.test(compact)) return true;
  if (/可供选择|多种选择|任选其一|交费方式分为|保险期间分为|或分期交纳/.test(compact)) {
    return true;
  }
  // Multiple payment options enumerated with delimiters
  const payOpts = compact.match(/(?:一次交清|趸交|[0-9]{1,2}年交|半年交|季交|月交|年交)/g) || [];
  if (payOpts.length >= 2 && /[、，,/或及]/.test(compact)) return true;
  // Multiple insurance-period options enumerated with delimiters (e.g. "保险期间：10年、20年、至70周岁、终身")
  const periodOpts = compact.match(/(?:终身|至[0-9]{1,3}周?岁|[0-9]{1,3}年期?)/g) || [];
  if (periodOpts.length >= 2 && /[、，,/或]/.test(compact) && /保险期间|保障期间/.test(compact)) {
    return true;
  }
  return false;
}

function lineContainingMatch(fullText: string, matchIndex: number): string {
  const lineStart = fullText.lastIndexOf('\n', Math.max(0, matchIndex - 1)) + 1;
  const lineEnd = fullText.indexOf('\n', matchIndex);
  return fullText.slice(lineStart, lineEnd === -1 ? undefined : lineEnd);
}

const PAY_FREQ_SOURCE =
  '(?:一次交清|一次性交清|一次性缴清|一次缴清|一次性交纳|一次性缴纳|一次交纳|趸交|趸缴|半年交|半年缴|按半年交纳?|每半年交纳?|不定期交纳?|年交|年缴|按年交纳?|按年缴纳|每年交纳?|季交|季缴|按季交纳?|每季交纳?|月交|月缴|按月交纳?|每月交纳?)';

const PAYMENT_CHANNEL_RE = /银行自动转账|银行代扣|柜面代收|委托银行|转账支付|微信支付|支付宝|银行划账/;

function extractCheckedOrSinglePayFreq(rawLine: string): string | null {
  if (!rawLine || PAYMENT_CHANNEL_RE.test(rawLine)) return null;
  // 1. Explicitly checked option wins immediately
  const checkedRx = new RegExp(`[✓✔☑√■●◆]\\s*(${PAY_FREQ_SOURCE})`);
  const checkedM = rawLine.match(checkedRx);
  if (checkedM?.[1]) return checkedM[1];

  // 2. Strip explicitly unchecked checkbox options like "□一次交清" or "○月交"
  const uncheckedRx = new RegExp(
    `[□☐○▢]\\s*(?:${PAY_FREQ_SOURCE}|其他[_—\\s]*)`,
    'g'
  );
  const cleaned = rawLine.replace(uncheckedRx, ' ');

  // 3. Collect all frequency tokens with safe left/right boundaries
  const tokenRx = new RegExp(
    `(?:^|[\\s|｜:：✓✔☑√■●◆R年身清交缴岁日天期]|\\d\\.\\d{2})(${PAY_FREQ_SOURCE})(?=[\\s|｜□☐○▢。，、；（）()R¥￥]|RMB|CNY|$)`,
    'g'
  );
  const hits: string[] = [];
  let m: RegExpExecArray | null;
  while ((m = tokenRx.exec(cleaned)) !== null) {
    if (m[1]) hits.push(m[1]);
  }
  if (hits.length === 0) return null;

  // If multiple DISTINCT frequencies appear unmarked on the same line (e.g. checkbox row whose checkmark is vector-drawn), do not guess!
  const distinctCanonical = Array.from(
    new Set(hits.map((h) => canonicalizeFieldValue('PayIntv', h)))
  );
  if (distinctCanonical.length > 1) return null;

  // Return last hit (in schedule tables, PayYears like "一次交清" precedes PayIntv like "趸交"/"一次交清")
  return hits[hits.length - 1];
}

function isPlanTableContext(lines: string[], headerIdx: number): boolean {
  const windowText = lines
    .slice(Math.max(0, headerIdx - 2), Math.min(lines.length, headerIdx + 3))
    .join(' ');
  return /险种名称|基本保险金额|保额|每期保险费|保险期间|保障期间|交费年期|交费期间|主附险/.test(
    windowText
  );
}

/** Prefer insurance-plan tables (交费频率/方式) over brochure "交费方式：" option lists and payment-channel lines. */
function extractPayIntvFromPlanTable(pages: PdfPageData[]): { value: string; page: number } | null {
  // Pass 1: Explicit plan-schedule table with 交费频率 / 交费方式 header
  for (const p of pages) {
    for (let i = 0; i < p.lines.length; i++) {
      const headerPair = `${p.lines[i]} ${p.lines[i + 1] || ''}`;
      const hasFreqHeader =
        /(?:交费|缴费)(?:频率|方式)/.test(p.lines[i]) ||
        (/(?:交费|缴费)\s*$/.test(p.lines[i]) && /^(?:频率|方式)/.test(p.lines[i + 1] || ''));
      if (!hasFreqHeader) continue;
      if (/[。；]/.test(p.lines[i])) continue;
      if (isProductGuideOptionListText(p.lines[i])) continue;
      if (!isPlanTableContext(p.lines, i)) continue;
      if (PAYMENT_CHANNEL_RE.test(p.lines[i]) && !/(?:交费|缴费)频率/.test(headerPair)) continue;

      for (let j = i; j <= Math.min(i + 10, p.lines.length - 1); j++) {
        const candidateLine = p.lines[j];
        if (j > i && /首期保险费|特别约定|本栏以下空白|投保人声明|银行代理|业务人员/.test(candidateLine)) {
          break;
        }
        if (isProductGuideOptionListText(candidateLine)) continue;
        if (j === i && !new RegExp(PAY_FREQ_SOURCE).test(candidateLine)) continue;
        const picked = extractCheckedOrSinglePayFreq(candidateLine);
        if (picked) {
          return { value: picked, page: p.pageNumber };
        }
      }
    }
  }

  // Pass 2: Explicit inline "交费方式：" / "交费频率：" (not payment channels, not option lists)
  for (const p of pages) {
    for (let i = 0; i < p.lines.length; i++) {
      const line = p.lines[i];
      if (!/(?:交费|缴费)(?:频率|方式)[：:\s]/.test(line)) continue;
      if (isProductGuideOptionListText(line)) continue;
      if (/[。；]/.test(line) && /可选择|分为|按照|约定/.test(line)) continue;
      const afterLabel = line
        .replace(/^.*?(?:交费|缴费)(?:频率|方式)[：:\s]*/, '')
        .split(/(?:交费期间|交费年期|保险期间|保障期间|基本保险金额|每期保险费|首期|银行|开户|账号|年金|红利)/)[0];
      const sameLinePicked = extractCheckedOrSinglePayFreq(afterLabel);
      if (sameLinePicked) {
        return { value: sameLinePicked, page: p.pageNumber };
      }
      // Single inline "交费方式：5年交" (not an option list) indicates 年交
      if (/^\s*[0-9]{1,2}\s*年交(?:\s|$|[。，；|｜])/.test(afterLabel)) {
        return { value: '年交', page: p.pageNumber };
      }
      // Value on immediately following line if label line had no payment-channel values
      if (!PAYMENT_CHANNEL_RE.test(line) && i + 1 < p.lines.length) {
        const nextLine = p.lines[i + 1];
        if (!isProductGuideOptionListText(nextLine) && !/[。；]/.test(nextLine)) {
          const nextPicked = extractCheckedOrSinglePayFreq(nextLine);
          if (nextPicked) {
            return { value: nextPicked, page: p.pageNumber };
          }
        }
      }
    }
  }

  // Pass 3: Safe fallback from plan-schedule table with 交费期间/交费年期 (only when no explicit frequency column exists)
  for (const p of pages) {
    for (let i = 0; i < p.lines.length; i++) {
      if (
        /(?:交费|缴费)(?:期间|年期)/.test(p.lines[i]) &&
        !/[。；]/.test(p.lines[i]) &&
        isPlanTableContext(p.lines, i)
      ) {
        for (let j = i + 1; j <= Math.min(i + 8, p.lines.length - 1); j++) {
          const candidateLine = p.lines[j];
          if (/首期保险费|特别约定|本栏以下空白/.test(candidateLine)) break;
          if (isProductGuideOptionListText(candidateLine)) continue;
          // Prefer any explicit frequency on the row (e.g. 月交/季交/一次交清/趸交/年交)
          const explicit = extractCheckedOrSinglePayFreq(candidateLine);
          if (explicit) {
            return { value: explicit, page: p.pageNumber };
          }
          // Only infer 年交 when the row unambiguously has a multi-year PayYears (e.g. "终身 5年" or "20年 5年")
          const cleaned = stripRiskNamePrefix(candidateLine);
          const yearNums = Array.from(
            cleaned.matchAll(/(?<![0-9.])([0-9]{1,2})\s*年(?!\s*[0-9]{1,2}\s*月)/g)
          );
          const hasLifelongOrToAge = /(?:被保险人终身|保至终身|至终身|终身|保?至\s*[0-9]{1,3}\s*周?岁)/.test(cleaned);
          if (yearNums.length >= 2 || (yearNums.length === 1 && hasLifelongOrToAge)) {
            return { value: '年交', page: p.pageNumber };
          }
        }
      }
    }
  }
  return null;
}

/** Strips leading product/risk name so keywords like "终身寿险" or "10年两全保险" don't pollute period/pay columns. */
function stripRiskNamePrefix(row: string): string {
  // If an amount appears on the row, columns after/around amounts are the numeric/period columns.
  // Specifically strip product name suffixes like "终身寿险", "年金保险", "重大疾病保险", "两全保险", "意外伤害保险", "医疗保险".
  return row.replace(
    /^.*?((?:终身寿险|养老年金保险|年金保险|重大疾病保险|两全保险|意外伤害保险|医疗保险|定期寿险|护理保险|失能收入损失保险|重大疾)(?:[（(][^）)]*[）)])*)/,
    ' '
  );
}

interface OrderedPeriodToken {
  kind: 'period' | 'singlePay';
  value: string;
  index: number;
}

function extractOrderedPeriodTokens(row: string): OrderedPeriodToken[] {
  const cleaned = stripRiskNamePrefix(row);
  const rx = new RegExp(
    [
      '(?<singlePay>一次交清|一次性交清|一次缴清|趸交|趸缴)',
      '(?<dateRange>[0-9]{4}[-年/.][0-9]{1,2}[-月/.][0-9]{1,2}日?[零时起\\s]*[至\\-—~到][0-9]{4}[-年/.][0-9]{1,2}[-月/.][0-9]{1,2}日?(?:二十四时止|24时止|零时止)?)',
      '(?<toAge>至被保险人年满\\s*[0-9一二两三四五六七八九十]{1,3}\\s*周?岁(?:后的首个(?:保单|保险单?)周年日(?:零时)?)?|保?至(?:被保险人)?\\s*[0-9一二两三四五六七八九十]{1,3}\\s*周?岁)',
      '(?<lifelong>(?:被保险人终身|保至终身|至被保险人终身|至终身|保终身|终身|终生)(?!寿险|保险|护理|重疾|年金|险))',
      '(?<years>(?<![0-9.])(?:[0-9]{1,3}|[一二两三四五六七八九十]{1,3})\\s*年(?:期)?(?!(?:\\s*[0-9]{1,2}\\s*月|交|缴)))',
      '(?<days>(?<![0-9.])(?:[0-9]{1,4})\\s*(?:天|日)(?!内|起))',
    ].join('|'),
    'g'
  );
  const tokens: OrderedPeriodToken[] = [];
  let m: RegExpExecArray | null;
  while ((m = rx.exec(cleaned)) !== null) {
    const g = m.groups || {};
    if (g.singlePay) {
      tokens.push({ kind: 'singlePay', value: g.singlePay.replace(/\s+/g, ''), index: m.index });
    } else {
      const val = (g.dateRange || g.toAge || g.lifelong || g.years || g.days || '').replace(/\s+/g, '');
      if (val) {
        tokens.push({ kind: 'period', value: val, index: m.index });
      }
    }
  }
  return tokens;
}

/** Prefer schedule-table 保险期间/保障期间 (column-order aware) over brochure/clause "保险期间：..." prose. */
function extractYearsFromPages(pages: PdfPageData[]): { value: string; page: number } | null {
  // Pass 1: Plan-schedule table with 保险期间 / 保障期间 column header
  for (const p of pages) {
    for (let i = 0; i < p.lines.length; i++) {
      const line = p.lines[i];
      const nextLine = p.lines[i + 1] || '';
      const hasYearsHeader =
        /(?:保险期间|保障期间)/.test(line) ||
        (/(?:保险|保障)\s*$/.test(line) && /^期间/.test(nextLine));
      if (!hasYearsHeader) continue;
      if (/[。；]/.test(line)) continue;
      if (isProductGuideOptionListText(line)) continue;
      if (!isPlanTableContext(p.lines, i)) continue;

      // Determine column order between 保险期间/保障期间 and 交费年期/交费期间
      const headerWindow = `${line} ${nextLine}`;
      const yearsPos = headerWindow.search(/保险期间|保障期间/);
      const payYearsPos = headerWindow.search(/(?:交费|缴费)(?:年期|期间)/);
      const payBeforeYears = payYearsPos >= 0 && yearsPos >= 0 && payYearsPos < yearsPos;

      for (let j = i + 1; j <= Math.min(i + 10, p.lines.length - 1); j++) {
        const candidateLine = p.lines[j];
        if (/首期保险费|特别约定|本栏以下空白|投保人声明|银行代理|业务人员/.test(candidateLine)) {
          break;
        }
        if (/[。；]/.test(candidateLine) || isProductGuideOptionListText(candidateLine)) continue;
        // Skip header continuation lines
        if (/^(?:份数|档次|（元）|\(元\)|交费|每期|基本保险金额|保险期间|保障期间)/.test(candidateLine.trim())) {
          continue;
        }

        const tokens = extractOrderedPeriodTokens(candidateLine);
        if (tokens.length === 0) continue;

        if (payBeforeYears && tokens.length >= 2 && tokens[1].kind === 'period') {
          return { value: tokens[1].value, page: p.pageNumber };
        }
        const firstPeriod = tokens.find((t) => t.kind === 'period');
        if (firstPeriod) {
          return { value: firstPeriod.value, page: p.pageNumber };
        }
      }
    }
  }

  // Pass 2: Explicit inline "保险期间：" / "保障期间：" (prefer non-clause pages, skip option lists)
  const yearsInlineRx =
    /(?:保险期间|保障期间)[：:]\s*(被保险人终身|保至终身|至被保险人终身|至终身|保终身|终身|终生|[0-9]{4}[-年/.][0-9]{1,2}[-月/.][0-9]{1,2}日?[零时起\s]*[至\-—~到][0-9]{4}[-年/.][0-9]{1,2}[-月/.][0-9]{1,2}日?(?:二十四时止|24时止|零时止)?|至被保险人年满\s*[0-9一二两三四五六七八九十]{1,3}\s*周?岁(?:后的首个(?:保单|保险单?)周年日(?:零时)?)?|保?至(?:被保险人)?\s*[0-9一二两三四五六七八九十]{1,3}\s*周?岁|[0-9]{1,3}\s*年(?:期)?|[一二两三四五六七八九十]{1,3}年(?:期)?|[0-9]{1,4}\s*[天日])(?=[\s。，、；|｜]|$)/;

  let clauseFallback: { value: string; page: number } | null = null;
  for (const p of pages) {
    const isClauseLikePage = /条款目录|条款阅读指引|责任免除|我们保什么/.test(p.fullText) && !/保险合同编号|基本保险金额/.test(p.fullText);
    for (const line of p.lines) {
      if (isProductGuideOptionListText(line)) continue;
      const m = line.match(yearsInlineRx);
      if (m?.[1]) {
        const val = m[1].replace(/\s+/g, '').replace(/[。，、；.,;]+$/, '');
        if (!isClauseLikePage) {
          return { value: val, page: p.pageNumber };
        }
        if (!clauseFallback) {
          clauseFallback = { value: val, page: p.pageNumber };
        }
      }
    }
  }
  return clauseFallback;
}

const BNF_CLAUSE_NOISE_RE =
  /故意|杀害|丧失|可以指定|如未指定|若未指定|未指定.*法定|视为法定|则为法定|默认.*法定|作为被保险人的遗产|变更受益人|受益人的指定|填写说明/;

const BNF_HEADER_OR_NOISE_WORDS = new Set([
  '姓名',
  '受益人',
  '受益人姓名',
  '身故受益人',
  '身故保险金受益人',
  '生存受益人',
  '满期受益人',
  '性别',
  '国籍',
  '出生日期',
  '证件类型',
  '证件号码',
  '证件有效期',
  '证件有效期限',
  '受益顺序',
  '受益顺位',
  '顺位',
  '顺序',
  '受益比例',
  '受益份额',
  '份额',
  '比例',
  '与被保险人关系',
  '与投保人关系',
  '关系',
  '类型',
  '受益类型',
  '身故',
  '生存',
  '指定',
  '指定表',
  '指定如下',
  '信息',
  '情况',
  '资料',
  '明细',
  '列表',
  '表',
  '变更',
  '如下',
  '见下表',
  '详见下表',
  '见附表',
  '同下',
  '无',
  '空白',
  '本栏以下空白',
  '以下空白',
  '男',
  '女',
  '身份证',
  '居民身份证',
  '护照',
  '户口簿',
  '出生医学证明',
  '军官证',
  '长期',
  '中国',
  '汉族',
  '配偶',
  '夫妻',
  '妻子',
  '丈夫',
  '父亲',
  '母亲',
  '父母',
  '父子',
  '母子',
  '父女',
  '母女',
  '祖孙',
  '其他亲属',
  '儿子',
  '女儿',
  '子女',
  '本人',
  '兄弟',
  '姐妹',
  '祖父',
  '祖母',
  '外祖父',
  '外祖母',
  '孙子',
  '孙女',
  '法定',
  '法定受益人',
  '法定继承人',
  '第一顺序',
  '第二顺序',
  '第三顺序',
]);

function isValidBeneficiaryPersonName(token: string): boolean {
  const t = token.replace(/[（(][^）)]*[）)]/g, '').trim();
  if (!t || t.length < 2 || t.length > 20) return false;
  if (BNF_HEADER_OR_NOISE_WORDS.has(t)) return false;
  if (/[0-9%：:。；，、！？|｜□☐✓✔☑√]/.test(t)) return false;
  if (/^(?:第[一二三四五六七八九十]+|与被保险人|受益|证件|保险|合同|本栏|以下|填写|签名|签字|日期)/.test(t)) {
    return false;
  }
  return /^[\u4e00-\u9fa5·•]{2,8}$/.test(t) || /^[A-Za-z][A-Za-z\s.]{1,19}$/.test(t);
}

function extractNamesFromBeneficiaryTableRow(row: string): string[] {
  if (!row || BNF_CLAUSE_NOISE_RE.test(row)) return [];
  if (/^\s*(?:男\s*女|身份证\s*护照|年\s*月\s*日)/.test(row)) return [];
  // Skip pure table header rows
  const headerHits = (
    row.match(/姓名|性别|证件类型|证件号码|受益顺序|受益比例|受益份额|与被保险人关系/g) || []
  ).length;
  if (headerHits >= 2) return [];

  // Key-value format on row: "姓名：张三 ... 姓名：李四"
  const kvNames: string[] = [];
  const kvRx = /(?:受益人姓名|姓名)[：:]\s*([^\s，,。；|｜/]+)/g;
  let km: RegExpExecArray | null;
  while ((km = kvRx.exec(row)) !== null) {
    if (isValidBeneficiaryPersonName(km[1])) {
      kvNames.push(km[1]);
    }
  }
  if (kvNames.length > 0) return kvNames;

  // Tabular data row: must have at least one beneficiary-row signal (gender, ID type/number, %, order, relation)
  const hasRowSignal =
    /(?:^|\s|｜|\|)(?:男|女)(?:\s|$|｜|\|)|身份证|护照|户口簿|出生医学证明|军官证|[0-9]{6,}[0-9Xx*]{2,}|[0-9]{1,3}%|第[1-9一二三]顺[序位]|配偶|父亲|母亲|父母|父子|母子|父女|母女|祖孙|儿子|女儿|子女|丈夫|妻子|夫妻|本人/.test(
      row
    );
  if (!hasRowSignal) return [];

  const tokens = row
    .replace(/[|｜]/g, ' ')
    .split(/\s+/)
    .map((s) => s.trim())
    .filter(Boolean);

  for (const tok of tokens) {
    if (isValidBeneficiaryPersonName(tok)) {
      return [tok];
    }
  }
  return [];
}

/** Structured extractor for 身故受益人 supporting inline labels, checkboxes, 法定, and multi-row beneficiary tables. */
function extractBnfNamesFromPages(pages: PdfPageData[]): { value: string; page: number } | null {
  let statutoryFallback: { value: string; page: number } | null = null;

  for (const p of pages) {
    const isClauseOnlyPage =
      /条款目录|条款阅读指引|责任免除|保险责任/.test(p.fullText) &&
      !/保险合同编号|投保单号|基本保险金额|被保险人姓名|被保险人[：:]/.test(p.fullText);
    if (isClauseOnlyPage) continue;

    for (let i = 0; i < p.lines.length; i++) {
      const line = p.lines[i];
      const isExplicitStatutoryInline = /身故(?:保险金)?受益人[：:]\s*(?:按)?法定/.test(line);
      if (!isExplicitStatutoryInline && BNF_CLAUSE_NOISE_RE.test(line)) continue;

      const isDeathBnfLine = /身故(?:保险金)?受益人/.test(line);
      const isGenericBnfTableHeader =
        !isDeathBnfLine &&
        !/生存(?:保险金)?受益人|满期(?:保险金)?受益人/.test(line) &&
        /受益人/.test(line) &&
        (/受益顺序|受益比例|受益份额/.test(line) ||
          /受益顺序|受益比例|受益份额/.test(p.lines[i + 1] || ''));

      if (!isDeathBnfLine && !isGenericBnfTableHeader) continue;

      // 1. Check explicit inline value on the same line (when labeled with colon or clean space)
      if (isDeathBnfLine) {
        const inlineM = line.match(/身故(?:保险金)?受益人([：:]|\s+)(.+)$/);
        if (inlineM) {
          const delim = inlineM[1];
          const rawRest = inlineM[2];
          // Check checkboxes first
          const cbStat = rawRest.match(/[✓✔☑√■●◆]\s*((?:按)?法定(?:受益人|继承人)?)/);
          if (cbStat) {
            return { value: cbStat[1], page: p.pageNumber };
          }
          const designatedChecked = /[✓✔☑√■●◆]\s*指定/.test(rawRest);
          if (!designatedChecked) {
            const cleanedRest = rawRest
              .replace(/[□☐○▢]\s*[\u4e00-\u9fa5A-Za-z（）()]+/g, ' ')
              .split(
                /(?:生存(?:保险金)?受益人|满期(?:保险金)?受益人|年金受益人|受益顺序|受益比例|受益份额|与被保险人关系|与投保人关系|性别|证件类型|证件号码|出生日期|国籍|职业|联系电话|特别约定|首期保险费|本栏以下空白|注[：:])/
              )[0]
              .trim()
              .replace(/[。，、；.,;]+$/, '');

            if (/^(?:按)?法定(?:受益人|继承人|继承|顺序)?(?:[（(][^）)]*[）)])?$/.test(cleanedRest)) {
              return { value: cleanedRest, page: p.pageNumber };
            }
            if (/^(?:同被保险人|被保险人本人|被保险人)$/.test(cleanedRest)) {
              return { value: cleanedRest, page: p.pageNumber };
            }
            // Extract named beneficiaries on the same line (require colon or strict name-only tokens)
            const candidateTokens = cleanedRest
              .replace(/[（(][^）)]*[）)]/g, '')
              .split(/[、,，;；/\s]+/)
              .map((s) => s.trim())
              .filter(Boolean);
            const validNames = candidateTokens.filter(isValidBeneficiaryPersonName);
            if (
              validNames.length > 0 &&
              (delim.includes('：') || delim.includes(':') || validNames.length === candidateTokens.length)
            ) {
              return { value: Array.from(new Set(validNames)).join('、'), page: p.pageNumber };
            }
          }
        }
      }

      // 2. Scan table / section rows below the heading
      const collectedNames: string[] = [];
      let sawStatutoryText: string | null = null;
      for (let j = i + 1; j <= Math.min(i + 18, p.lines.length - 1); j++) {
        const sub = p.lines[j];
        if (
          /^(?:生存(?:保险金)?受益人|满期(?:保险金)?受益人|险种名称|保险计划|基本保险金额|投保人(?:信息|资料|声明)?|被保险人(?:信息|资料)|特别约定|首期保险费|银行代理|业务人员|销售人员|声明与授权|投保人签[名字]|客户须知|温馨提示|批注栏)/.test(
            sub.trim()
          )
        ) {
          break;
        }
        if (/^(?:注|说明|提示|温馨提示|备注)[：:]/.test(sub.trim()) || BNF_CLAUSE_NOISE_RE.test(sub)) {
          continue;
        }
        if (/本栏以下空白/.test(sub)) {
          if (collectedNames.length > 0 || sawStatutoryText) break;
          continue;
        }

        const rowNames = extractNamesFromBeneficiaryTableRow(sub);
        if (rowNames.length > 0) {
          for (const name of rowNames) {
            if (!collectedNames.includes(name)) collectedNames.push(name);
          }
        } else if (j === i + 1 && isDeathBnfLine) {
          // Handle concise block: "身故受益人\n王小明、李小红"
          const directTokens = sub
            .replace(/[（(][^）)]*[）)]/g, '')
            .split(/[、,，;；/\s]+/)
            .map((s) => s.trim())
            .filter(Boolean);
          if (directTokens.length > 0 && directTokens.every(isValidBeneficiaryPersonName)) {
            for (const name of directTokens) {
              if (!collectedNames.includes(name)) collectedNames.push(name);
            }
          }
        }

        // Check if row explicitly states 法定 (not unchecked □法定)
        const withoutUnchecked = sub.replace(/[□☐○▢]\s*法定(?:受益人|继承人)?/g, ' ');
        const statM = withoutUnchecked.match(
          /(?:^|[\s|｜✓✔☑√■●◆：:])((?:按)?法定(?:受益人|继承人)?)(?=[\s|｜（(。，；]|$)/
        );
        if (statM && !sawStatutoryText) {
          sawStatutoryText = statM[1];
        }
      }

      if (collectedNames.length > 0) {
        return { value: collectedNames.join('、'), page: p.pageNumber };
      }
      if (sawStatutoryText && !statutoryFallback) {
        statutoryFallback = { value: sawStatutoryText, page: p.pageNumber };
      }
    }
  }

  return statutoryFallback;
}

function escapeRegExpLiteral(s: string): string {
  return s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

function extractValidDateFromSegment(rawSeg: string): string | null {
  const seg = rawSeg.trim();
  if (!seg) return null;

  // 1. Date range: e.g. "2024-10-21至2044-10-21" or "2024年10月21日至长期"
  const rangeM = seg.match(
    /([0-9]{4}\s*[-年/.]\s*[0-9]{1,2}\s*[-月/.]\s*[0-9]{1,2}\s*日?|[0-9]{8})\s*(?:至|-|—|~|到)\s*([0-9]{4}\s*[-年/.]\s*[0-9]{1,2}\s*[-月/.]\s*[0-9]{1,2}\s*日?|[0-9]{8}|长期有效|长期|永久有效|永久)/
  );
  if (rangeM) {
    const right = rangeM[2].replace(/\s+/g, '');
    if (/^(?:长期有效|长期|永久有效|永久)$/.test(right)) return '长期';
    return right;
  }

  // 2. Concrete single date (takes precedence over trailing unchecked/template "长期", e.g. "2044年10月21日长期")
  const dateM = seg.match(/(?:至\s*)?([0-9]{4}\s*[-年/.]\s*[0-9]{1,2}\s*[-月/.]\s*[0-9]{1,2}\s*日?)/);
  if (dateM?.[1]) return dateM[1].replace(/\s+/g, '');

  const compact8M = seg.match(/(?<![0-9])([1239][0-9]{3}(?:0[1-9]|1[0-2])(?:0[1-9]|[12][0-9]|3[01]))(?![0-9])/);
  if (compact8M?.[1]) return compact8M[1];

  // 3. Explicitly checked long-term checkbox
  const checkedLong = seg.match(/[✓✔☑√■●◆]\s*(长期有效|长期|永久有效|永久)/);
  if (checkedLong?.[1]) return checkedLong[1];

  // 4. Bare long-term (after stripping unchecked checkboxes like "□长期")
  const stripped = seg.replace(/[□☐○▢]\s*(?:长期有效|长期|永久有效|永久|短期)/g, ' ');
  const bareLong = stripped.match(
    /(?:^|[\s：:])(长期有效|长期|永久有效|永久)(?=[\s。，、；|｜]|职业|联系|电话|地址|性别|出生|国籍|婚姻|与投保人|邮箱|邮编|证件|$)/
  );
  if (bareLong?.[1]) return bareLong[1];

  return null;
}

function isProseNoticeForPersonSection(line: string): boolean {
  if (/★.*指定受益人/.test(line)) return false;
  if (
    /(?:^|\s)[0-9]{1,2}[.、．]\s*(?:若|请|本|投保|被保|如|我公司|一切|根据)/.test(line) ||
    /若您未填写|我公司将依据|《中华人民共和国保险法》|如实告知|提示书|责任免除|履行给付保险金|视为自动撤销|合同无效/.test(
      line
    )
  ) {
    return true;
  }
  return /[。；]/.test(line) && line.length > 28 && !/证件有效|有效期限|有效期至|姓名[：:]/.test(line);
}

/** Section-scoped extractor for 被保险人证件有效期 so 投保人/受益人 validity dates never hijack 被保险人. */
function extractInsuredIdValidDateFromPages(
  pages: PdfPageData[]
): { value: string; page: number } | null {
  // Detect whether 投保人 & 被保险人 are the same person, and grab names & ID numbers if available
  const allText = pages.map((p) => p.fullText).join('\n');
  const appntNameMatch =
    allText.match(/投保人姓名[：:\s]*([^\s（(：:\d][^\s（(：:]{0,20}?)(?=性别|证件|\s|$)/) ||
    allText.match(/投保人[：:\s]+([^\s（(：:\d][^\s（(：:]{0,20}?)(?=性别|证件|\s|$)/);
  const insuredNameMatch =
    allText.match(/被保险人姓名[：:\s]*([^\s(（：:\d][^\s(（：:]{0,20}?)(?=性别|证件|与投保人|\s|$)/) ||
    allText.match(/被保险人[：:\s]+([^\s(（：:\d][^\s(（：:]{0,20}?)(?=性别|证件|与投保人|\s|$)/) ||
    allText.match(/被保人[：:\s]+([^\s(（：:\d][^\s(（：:]{0,20}?)(?=性别|证件|与投保人|\s|$)/);
  const appntName = appntNameMatch?.[1]?.trim() || '';
  const insuredName = insuredNameMatch?.[1]?.trim() || '';

  const appntIdMatch = allText.match(
    /投保人[^\n]{0,50}证件(?:类型及)?号码[：:\s]*(?:身份证|护照)?\s*([0-9Xx*]{8,22})/
  );
  const insuredIdMatch = allText.match(
    /被保险人[^\n]{0,50}证件(?:类型及)?号码[：:\s]*(?:身份证|护照)?\s*([0-9Xx*]{8,22})|被保险人证件[：:\s]*(?:身份证|护照)?\s*([0-9Xx*]{8,22})/
  );
  const appntIdNo = appntIdMatch?.[1] || '';
  const insuredIdNo = insuredIdMatch?.[1] || insuredIdMatch?.[2] || '';

  let samePersonHint =
    /被保险人[：:\s]*(?:同投保人|本人)|与投保人关系[：:\s]*本人|被保(?:险)?人是投保人的[：:\s]*[✓✔☑√■●◆]\s*本人|(?<!若|如|如果|当)投保人与被保险人为同一人|投\/被保险人/.test(
      allText
    );
  if (appntIdNo && insuredIdNo) {
    samePersonHint = appntIdNo === insuredIdNo;
  } else if (appntName && insuredName && appntName !== insuredName) {
    samePersonHint = false;
  }

  const distinctInsuredNameRx =
    insuredName && insuredName !== appntName
      ? new RegExp(`姓名[：:\\s]*${escapeRegExpLiteral(insuredName)}(?=[\\s性别出生证件国籍|｜]|$)`)
      : null;
  const distinctAppntNameRx =
    appntName && appntName !== insuredName
      ? new RegExp(`姓名[：:\\s]*${escapeRegExpLiteral(appntName)}(?=[\\s性别出生证件国籍|｜]|$)`)
      : null;

  type PersonSection = 'unknown' | 'applicant' | 'insured' | 'beneficiary' | 'other';
  const insuredCandidates: Array<{ value: string; page: number }> = [];
  const unknownCandidates: Array<{ value: string; page: number }> = [];
  const applicantCandidates: Array<{ value: string; page: number }> = [];

  for (const p of pages) {
    let section: PersonSection = 'unknown';
    let dualColOrder: 'none' | 'appnt_first' | 'insured_first' = 'none';

    for (let i = 0; i < p.lines.length; i++) {
      const line = p.lines[i];
      // Skip blank beneficiary / form template rows
      if (/受益顺序|法定继承人|男女出生日期/.test(line) || /姓名[：:]\s*国籍/.test(line)) {
        if (/受益顺序|法定继承人/.test(line) && !isProseNoticeForPersonSection(line)) {
          section = 'beneficiary';
          dualColOrder = 'none';
        }
        continue;
      }

      if (isProseNoticeForPersonSection(line)) {
        continue;
      }

      // Detect vertical sidebar headers ("被 / 保 / 险 / 人" or "投 / 保 / 人")
      const next1 = (p.lines[i + 1] || '').trim();
      const next2 = (p.lines[i + 2] || '').trim();
      const next3 = (p.lines[i + 3] || '').trim();
      const isVerticalInsuredStart =
        /^被(?:姓名|性别|出生|证件|联系|$)/.test(line.trim()) &&
        /^保/.test(next1) &&
        /^险/.test(next2) &&
        (/^人/.test(next3) || next2.startsWith('险人'));
      const isVerticalAppntStart =
        /^投(?:姓名|性别|出生|证件|职业|联系|$)/.test(line.trim()) &&
        /^保/.test(next1) &&
        /^人/.test(next2);

      // Detect side-by-side 2-column headers ("投保人信息   被保险人信息")
      const appntHdrIdx = line.search(/(?:^|[\s|｜])投保人(?:信息|资料|基本|姓名|[：:\s])/);
      const insuredHdrIdx = line.search(
        /(?:^|[\s|｜])被保(?:险)?人(?:信息|资料|基本|姓名|是投保人的|[：:\s])/
      );
      const isAppntLine =
        (appntHdrIdx >= 0 &&
          !/与投保人关系|同投保人|被保(?:险)?人是投保人的|投保人声明|投保人签|投保人授权/.test(line)) ||
        isVerticalAppntStart ||
        Boolean(distinctAppntNameRx && distinctAppntNameRx.test(line));
      const isInsuredLine =
        (insuredHdrIdx >= 0 && !/与被保险人关系/.test(line)) ||
        isVerticalInsuredStart ||
        Boolean(distinctInsuredNameRx && distinctInsuredNameRx.test(line));

      if (isAppntLine && isInsuredLine && appntHdrIdx >= 0 && insuredHdrIdx >= 0) {
        dualColOrder = appntHdrIdx < insuredHdrIdx ? 'appnt_first' : 'insured_first';
        section = appntHdrIdx < insuredHdrIdx ? 'insured' : 'applicant';
      } else if (
        /★.*指定受益人|身故(?:保险金)?受益人|生存(?:保险金)?受益人|受益人信息|受益人资料|监护人信息/.test(
          line
        )
      ) {
        section = 'beneficiary';
        dualColOrder = 'none';
      } else if (isInsuredLine) {
        section = 'insured';
        dualColOrder = 'none';
      } else if (isAppntLine) {
        section = 'applicant';
        dualColOrder = 'none';
      } else if (
        /^(?:险种名称|保险计划|基本保险金额|首期保险费|特别约定|银行账号|声明与授权|投保人声明|业务人员|销售人员)/.test(
          line.trim()
        )
      ) {
        section = 'unknown';
        dualColOrder = 'none';
      }

      // Find all 证件有效期 / 证件有效期限 occurrences (and 有效期限/有效期至 when in ID/person context)
      const hasIdContextNearby =
        section === 'insured' ||
        section === 'applicant' ||
        /证件/.test(p.lines.slice(Math.max(0, i - 2), i + 1).join(' '));
      const labelRx = hasIdContextNearby
        ? /(?<!合同|保单|保险|授权|银行卡)(?:证件有效(?:期限|期|日期|至)?|有效期限|有效期至)/g
        : /(?<!合同|保单|保险|授权|银行卡)证件有效(?:期限|期|日期|至)?/g;
      const labelHits: Array<{ index: number; end: number }> = [];
      let lm: RegExpExecArray | null;
      while ((lm = labelRx.exec(line)) !== null) {
        labelHits.push({ index: lm.index, end: lm.index + lm[0].length });
      }
      if (labelHits.length === 0) continue;

      const resolvedSlots: Array<{ slotIdx: number; index: number; value: string | null }> = [];
      for (let k = 0; k < labelHits.length; k++) {
        const hit = labelHits[k];
        const nextHitStart = k + 1 < labelHits.length ? labelHits[k + 1].index : line.length;
        const rawSlice = line.slice(hit.end, nextHitStart);
        const boundedSlice = rawSlice
          .replace(/^[：:\s]+/, '')
          .split(
            /(?:联系电话|联系地址|通讯地址|居住地址|职业代码|职业|国籍|婚姻|出生日期|性别|投保人|被保险人|被保人|受益人|邮箱|邮编|电子邮箱|E-mail|收入|身高|体重)/i
          )[0];

        let extracted = extractValidDateFromSegment(boundedSlice);
        // Tabular / next-line value fallback when label had no value on the same line
        if (!extracted && labelHits.length === 1 && !/[0-9]{4}|长期|永久/.test(boundedSlice)) {
          for (let j = i + 1; j <= Math.min(i + 2, p.lines.length - 1); j++) {
            const nextL = p.lines[j];
            if (
              /投保人|被保险人|受益人|险种名称|基本保险金额|特别约定|受益顺序|法定继承人/.test(nextL)
            ) {
              break;
            }
            const nextVal = extractValidDateFromSegment(nextL);
            if (nextVal) {
              extracted = nextVal;
              break;
            }
          }
        }
        resolvedSlots.push({ slotIdx: k, index: hit.index, value: extracted });
      }

      // Dual-column same-line assignment using slot index (preserves ownership even when one column is blank)
      if (labelHits.length >= 2 && dualColOrder !== 'none') {
        const slot0 = resolvedSlots[0]?.value;
        const slot1 = resolvedSlots[1]?.value;
        if (dualColOrder === 'appnt_first') {
          if (slot0) applicantCandidates.push({ value: slot0, page: p.pageNumber });
          if (slot1) insuredCandidates.push({ value: slot1, page: p.pageNumber });
        } else {
          if (slot0) insuredCandidates.push({ value: slot0, page: p.pageNumber });
          if (slot1) applicantCandidates.push({ value: slot1, page: p.pageNumber });
        }
        continue;
      }

      for (const rm of resolvedSlots) {
        if (!rm.value) continue;
        // Determine inline owner from the closest person keyword BEFORE this match on the same line
        const prefix = line.slice(0, rm.index);
        const lastInsured = Math.max(
          prefix.lastIndexOf('被保险人'),
          prefix.lastIndexOf('被保人')
        );
        const lastAppntRaw = prefix.lastIndexOf('投保人');
        const lastAppnt =
          lastAppntRaw >= 0 &&
          !/^(?:与|同)/.test(prefix.slice(Math.max(0, lastAppntRaw - 1), lastAppntRaw))
            ? lastAppntRaw
            : -1;
        const lastBnf = prefix.lastIndexOf('受益人');

        let owner: PersonSection = section;
        const maxInline = Math.max(lastInsured, lastAppnt, lastBnf);
        if (maxInline >= 0) {
          if (lastInsured === maxInline) owner = 'insured';
          else if (lastAppnt === maxInline) owner = 'applicant';
          else owner = 'beneficiary';
        } else if (insuredIdNo && line.includes(insuredIdNo) && insuredIdNo !== appntIdNo) {
          owner = 'insured';
        } else if (appntIdNo && line.includes(appntIdNo) && appntIdNo !== insuredIdNo) {
          owner = 'applicant';
        } else if (insuredIdNo && line.includes(insuredIdNo)) {
          owner = 'insured';
        }

        if (owner === 'insured') {
          insuredCandidates.push({ value: rm.value, page: p.pageNumber });
        } else if (owner === 'applicant') {
          applicantCandidates.push({ value: rm.value, page: p.pageNumber });
        } else if (owner === 'unknown') {
          unknownCandidates.push({ value: rm.value, page: p.pageNumber });
        }
      }
    }
  }

  if (insuredCandidates.length > 0) return insuredCandidates[0];
  if (unknownCandidates.length > 0) return unknownCandidates[0];
  if (samePersonHint && applicantCandidates.length > 0) return applicantCandidates[0];
  return null;
}

function extractRiskNameFromPages(
  pages: PdfPageData[]
): { value: string; page: number } | null {
  // Pass 0: Prioritize "个人保险合同" page (typically PDF page 3) -> extract strictly below "投保险种"
  for (const p of pages) {
    const pageText = p.fullText || p.lines.join('\n');
    if (!isPersonalContractPageText(pageText)) {
      continue;
    }
    if (p.items && p.items.length > 0) {
      const fromItems = extractStackedRiskPlansFromItems(p.items, { onlyToubaoLabel: true });
      if (fromItems.length > 0) {
        return { value: fromItems[0], page: p.pageNumber };
      }
    }
    const fromLines = extractStackedRiskPlansFromLines(p.lines, { onlyToubaoLabel: true });
    if (fromLines.length > 0) {
      return { value: fromLines[0], page: p.pageNumber };
    }
    if (hasExplicitCoverRiskLabel(p.lines, true)) {
      return { value: '', page: p.pageNumber };
    }
  }

  // Pass 1: Cover-page / two-column stacked or inline 投保险种 / 主险产品 / 投保产品
  for (const p of pages) {
    const pageText = p.fullText || p.lines.join('\n');
    if (isDemoIllustrationPageText(pageText)) {
      continue;
    }
    if (p.items && p.items.length > 0) {
      const fromItems = extractStackedRiskPlansFromItems(p.items);
      if (fromItems.length > 0) {
        return { value: fromItems[0], page: p.pageNumber };
      }
    }
    const fromLines = extractStackedRiskPlansFromLines(p.lines);
    if (fromLines.length > 0) {
      return { value: fromLines[0], page: p.pageNumber };
    }
    // Fail-closed: if the cover/contract page explicitly has 投保险种 / 主险产品
    // with no product name underneath, report it as missing instead of falling
    // back to later schedule tables or product-manual illustration pages.
    if (hasExplicitCoverRiskLabel(p.lines)) {
      return { value: '', page: p.pageNumber };
    }
  }

  // Pass 2: Schedule table (险种名称 / 投保险种 / 产品名称 header -> data row below, with wrapped-line join)
  const scheduleRiskRe =
    /(?:^(?:\d{4,8}|主险|附加险|险)?\s*)([^\s：:]+(?:终身寿险|定期寿险|养老年金保险|年金保险|重大疾病保险|特定疾病保险|疾病保险|两全保险|意外伤害保险|意外保险|医疗保险|护理保险|失能收入损失保险|人寿保险|健康保险|综合保险|保障计划|保险计划|医疗险|重疾险|意外险|护理险|寿险|年金|保险)(?:（[^）]+）|\([^)]+\))*)/;
  const wrappedHeadRe =
    /(?:^(?:\d{4,8}|主险|附加险)?\s*)([^\s：:]{4,40}(?:年金保|终身寿|重大疾病保|养老年金保|两全保|医疗保|意外伤害保|护理保))(?:\s|$)/;
  for (const p of pages) {
    const pageText = p.fullText || p.lines.join('\n');
    if (isDemoIllustrationPageText(pageText)) {
      continue;
    }
    for (let i = 0; i < p.lines.length; i++) {
      if (/(?:险种名称|投保险种|产品名称|主险名称)/.test(p.lines[i])) {
        for (let j = i + 1; j <= Math.min(i + 7, p.lines.length - 1); j++) {
          const candidateLine = p.lines[j];
          const wrappedM = candidateLine.match(wrappedHeadRe);
          if (wrappedM && j + 1 < p.lines.length) {
            const nextTok = (p.lines[j + 1].trim().split(/\s+/)[0] || '').replace(/^[《〈]+|[》〉]+$/g, '');
            if (/^(?:险|保险)(?:[（(][^）)]*[）)])?$/.test(nextTok)) {
              return { value: `${wrappedM[1]}${nextTok}`, page: p.pageNumber };
            }
          }
          const riskMatch = candidateLine.match(scheduleRiskRe);
          if (riskMatch) {
            let rName = riskMatch[1].replace(/^保险(?=瑞众|华夏)/, '').replace(/^[《〈]+|[》〉]+$/g, '');
            if (j + 1 < p.lines.length) {
              const nextLine = p.lines[j + 1].trim();
              const contM = nextLine.match(/(?:^|\s)((?:险|保险)?(?:（[^）]+）|\([^)]+\)))/);
              if (contM && !rName.endsWith('）') && !rName.endsWith(')')) {
                rName += contM[1];
              }
            }
            return { value: rName, page: p.pageNumber };
          }
        }
      }
    }
  }

  return null;
}

function extractBankAccountFromPages(
  pages: PdfPageData[]
): { value: string; page: number } | null {
  for (const p of pages) {
    if (p.items && p.items.length > 0) {
      const fromItems = extractBankAccountFromItems(p.items);
      if (fromItems) {
        return { value: fromItems, page: p.pageNumber };
      }
    }
    const fromLines = extractBankAccountFromLines(p.lines);
    if (fromLines) {
      return { value: fromLines, page: p.pageNumber };
    }
  }
  return null;
}

function extractValueFromPdfPages(
  pages: PdfPageData[],
  xmlVal: string,
  spec: FieldSpec
): { value: string; page: number } {
  const normXml = normalizeForMatch(xmlVal);
  const aliases = spec.oldExpectedAlias ? spec.oldExpectedAlias(xmlVal) : [];

  // Dedicated high-precision extractors BEFORE generic labelPatterns
  if (spec.fieldKey === 'RiskName') {
    const fromRisk = extractRiskNameFromPages(pages);
    if (fromRisk) return fromRisk;
  }

  if (spec.fieldKey === 'AppntBankAccNo') {
    const fromBank = extractBankAccountFromPages(pages);
    if (fromBank) return fromBank;
  }

  if (spec.fieldKey === 'PayIntv') {
    const fromTable = extractPayIntvFromPlanTable(pages);
    if (fromTable) return fromTable;
  }

  if (spec.fieldKey === 'Years') {
    const fromYears = extractYearsFromPages(pages);
    if (fromYears) return fromYears;
  }

  if (spec.fieldKey === 'BnfNames') {
    const fromBnf = extractBnfNamesFromPages(pages);
    if (fromBnf) return fromBnf;
    // Never fall through to noisy generic fullText regex for BnfNames
    return { value: '', page: 1 };
  }

  if (spec.fieldKey === 'InsuredIdTypeValidDate') {
    const fromValidDate = extractInsuredIdValidDateFromPages(pages);
    if (fromValidDate) return fromValidDate;
    // Never fall through to unscoped regex that would grab 投保人/受益人 validity date
    return { value: '', page: 1 };
  }

  // 1. Anchored regex label pattern search across reconstructed lines (skip placeholder blanks & empty beneficiary template rows)
  let placeholderMatch: { value: string; page: number } | null = null;
  for (const p of pages) {
    for (const line of p.lines) {
      if (
        (spec.fieldKey === 'PayIntv' || spec.fieldKey === 'Years' || spec.fieldKey === 'PayYears') &&
        isProductGuideOptionListText(line)
      ) {
        continue;
      }
      for (const rx of spec.labelPatterns) {
        const m = line.match(rx);
        if (m && m[1]) {
          let val = m[1].trim().replace(/[。，、；.,;]+$/, '');
          if (spec.fieldKey === 'RiskName') {
            val = val.replace(/^[《〈]+|[》〉]+$/g, '').trim();
          }
          if (isPlaceholderExtractedValue(val)) {
            if (!placeholderMatch) placeholderMatch = { value: val, page: p.pageNumber };
            continue;
          }
          return { value: val, page: p.pageNumber };
        }
      }
    }
    // Also check fullText for multi-token label matches (same option-list skip as lines)
    for (const rx of spec.labelPatterns) {
      const re = new RegExp(rx.source, rx.flags.includes('g') ? rx.flags : `${rx.flags}g`);
      let m: RegExpExecArray | null;
      while ((m = re.exec(p.fullText)) !== null) {
        if (!m[1]) continue;
        let val = m[1].trim().replace(/[。，、；.,;]+$/, '');
        if (spec.fieldKey === 'RiskName') {
          val = val.replace(/^[《〈]+|[》〉]+$/g, '').trim();
        }
        if (
          (spec.fieldKey === 'PayIntv' || spec.fieldKey === 'Years' || spec.fieldKey === 'PayYears') &&
          isProductGuideOptionListText(lineContainingMatch(p.fullText, m.index))
        ) {
          continue;
        }
        if (isPlaceholderExtractedValue(val)) {
          if (!placeholderMatch) placeholderMatch = { value: val, page: p.pageNumber };
          continue;
        }
        return { value: val, page: p.pageNumber };
      }
    }
  }

  // 2. Tabular layout extraction for Amnt, PayYears, RiskName (header line -> data row below)
  if (spec.fieldKey === 'Amnt') {
    for (const p of pages) {
      for (let i = 0; i < p.lines.length; i++) {
        if (/基本保险金额/.test(p.lines[i])) {
          for (let j = i; j <= Math.min(i + 5, p.lines.length - 1); j++) {
            const candidateLine = p.lines[j];
            if (j === i && !/[0-9]/.test(candidateLine)) continue;
            const amtMatch = candidateLine.match(
              /(?:RMB|CNY|¥|￥)\s*[0-9,]+\.\d{2}|(?:RMB|CNY|¥|￥)\s*[0-9]+(?:\.\d{1,2})?/i
            );
            if (amtMatch) {
              return {
                value: amtMatch[0].replace(/\s+/g, ''),
                page: p.pageNumber,
              };
            }
          }
        }
      }
    }
  }

  if (spec.fieldKey === 'PayYears') {
    for (const p of pages) {
      for (let i = 0; i < p.lines.length; i++) {
        if (/交费(?:期间|年期)/.test(p.lines[i])) {
          for (let j = i + 1; j <= Math.min(i + 5, p.lines.length - 1); j++) {
            const candidateLine = p.lines[j];
            const pyMatch = candidateLine.match(
              /(一次交清|趸交|—————————|[0-9]{1,2}\s*年(?=(?:\s*(?:年|月|季|半年)?交|\s|$))|至\s*[0-9]{1,3}\s*周?岁)/
            );
            if (pyMatch) {
              return { value: pyMatch[1].replace(/\s+/g, ''), page: p.pageNumber };
            }
          }
        }
      }
    }
  }

  // 3. Exact XML value or alias match ONLY for high-entropy values (never generic prose words like "一次交清" or "长期")
  if (normXml.length > 0 && isHighEntropyToken(normXml)) {
    for (const p of pages) {
      const normPage = normalizeForMatch(p.fullText);
      if (normPage.includes(normXml)) {
        return { value: xmlVal, page: p.pageNumber };
      }
      for (const alias of aliases) {
        if (alias && isHighEntropyToken(normalizeForMatch(alias)) && normPage.includes(normalizeForMatch(alias))) {
          return { value: alias, page: p.pageNumber };
        }
      }
    }
  }

  // 4. Fuzzy prefix token match (catches truncated/tail-modified IDs like ContNo 2026155082668000)
  if (spec.fuzzyPrefixLen && normXml.length > spec.fuzzyPrefixLen) {
    const prefix = normXml.slice(0, spec.fuzzyPrefixLen);
    const escaped = prefix.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    const tokenRx = new RegExp(`(${escaped}[A-Za-z0-9*-]{2,})`, 'g');
    for (const p of pages) {
      const m = p.fullText.match(tokenRx);
      if (m && m[0]) {
        return { value: m[0], page: p.pageNumber };
      }
    }
  }

  // 5. Special handling for ShiftPremAndPrem fallback to numeric Prem alone
  if (spec.fieldKey === 'ShiftPremAndPrem') {
    const numMatch = xmlVal.match(/([0-9]+\.[0-9]{2})/);
    if (numMatch) {
      const numStr = numMatch[1];
      for (const p of pages) {
        if (p.fullText.includes(numStr)) {
          return { value: numStr, page: p.pageNumber };
        }
      }
    }
  }

  if (placeholderMatch) {
    return placeholderMatch;
  }

  return { value: '', page: 1 };
}

/**
 * Performs core field reconciliation across Old Platform PDF and New Platform PDF
 * (with optional XML baseline if rawXml is non-empty).
 */
export function reconcileThreeWay(
  parsedXml: ParsedXmlDataset,
  rawXml: string,
  oldPages: PdfPageData[],
  newPages: PdfPageData[]
): {
  checks: ThreeWayFieldCheck[];
  diffs: ContractFieldDiff[];
  lineDiffs: PageLineDiff[];
} {
  const checks: ThreeWayFieldCheck[] = [];
  const diffs: ContractFieldDiff[] = [];
  const hasXml = rawXml.trim().length > 0;

  CORE_FIELD_SPECS.forEach((spec, idx) => {
    const xmlVal = hasXml ? spec.getXmlValue(parsedXml, rawXml) : '';
    const oldRes =
      oldPages.length > 0
        ? extractValueFromPdfPages(oldPages, xmlVal, spec)
        : { value: '', page: 1 };
    const newRes =
      newPages.length > 0
        ? extractValueFromPdfPages(newPages, xmlVal, spec)
        : { value: '', page: 1 };

    const normXml = canonicalizeFieldValue(spec.fieldKey, xmlVal);
    const normOld = canonicalizeFieldValue(spec.fieldKey, oldRes.value);
    const normNew = canonicalizeFieldValue(spec.fieldKey, newRes.value);
    const aliases = (spec.oldExpectedAlias ? spec.oldExpectedAlias(xmlVal || newRes.value) : []).map(
      (a) => canonicalizeFieldValue(spec.fieldKey, a)
    );

    const oldMatchesExact = normOld !== '' && normOld === normXml;
    const oldMatchesAlias = normOld !== '' && aliases.includes(normOld);
    const oldMatchesXml = oldMatchesExact || oldMatchesAlias;

    const newMatchesExact = normNew !== '' && normNew === normXml;
    const newMatchesAlias = normNew !== '' && aliases.includes(normNew);
    const newMatchesXml = newMatchesExact || newMatchesAlias;

    let status: ThreeWayStatus = 'XML_ONLY';
    let note = '尚未上传基准文档 / 目标文档';

    if (!hasXml) {
      if (oldPages.length > 0 && newPages.length > 0) {
        const aliasSeed = (seed: string) =>
          spec.oldExpectedAlias ? spec.oldExpectedAlias(seed) : [];
        if (normOld !== '' && normOld === normNew) {
          status = 'MATCH';
          note = '基准文档与目标文档核对一致';
        } else if (
          areSemanticallyEquivalent(spec.fieldKey, oldRes.value, newRes.value, aliasSeed)
        ) {
          status = 'MATCH';
          note = `基准文档与目标文档取值语义一致（已归一格式差异：${oldRes.value} ≈ ${newRes.value}）`;
        } else if (normOld === '' && normNew === '') {
          status = 'BOTH_DIFF';
          note = '基准文档与目标文档均未检出该字段，无法判定一致';
        } else if (normOld !== '' && normNew === '') {
          status = 'NEW_PLATFORM_ERR';
          note = `目标文档未检出该字段（基准文档为 ${oldRes.value}）`;
        } else if (normOld === '' && normNew !== '') {
          status = 'OLD_PLATFORM_DIFF';
          note = `基准文档未检出该字段（目标文档为 ${newRes.value}）`;
        } else {
          status = 'NEW_PLATFORM_ERR';
          note = `目标文档(${newRes.value})与基准文档(${oldRes.value})不一致`;
        }
      } else if (newPages.length > 0) {
        status = 'NEW_MATCH_XML_ONLY';
        note = normNew
          ? `目标文档已提取(${newRes.value})，待上传基准文档比对`
          : '目标文档未检出该字段，待上传基准文档比对';
      } else if (oldPages.length > 0) {
        status = 'OLD_MATCH_XML_ONLY';
        note = normOld
          ? `基准文档已提取(${oldRes.value})，待上传目标文档比对`
          : '基准文档未检出该字段，待上传目标文档比对';
      }
    } else if (oldPages.length > 0 && newPages.length > 0) {
      if (oldMatchesXml && newMatchesXml && normOld === normNew) {
        status = 'MATCH';
        note = 'XML、基准文档、目标文档三方一致';
      } else if (oldMatchesExact && newMatchesExact) {
        status = 'MATCH';
        note = 'XML、基准文档、目标文档三方一致';
      } else if (oldMatchesAlias && newMatchesExact) {
        status = 'OLD_PLATFORM_DIFF';
        note = `基准文档做了字典转换(${xmlVal} → ${oldRes.value})，目标文档直接输出原始XML(${newRes.value})`;
      } else if (oldMatchesXml && !newMatchesXml) {
        status = 'NEW_PLATFORM_ERR';
        note =
          normNew === ''
            ? '目标文档未检出该字段（可能漏映射或空白），基准文档与XML一致'
            : `目标文档生成值(${newRes.value})与基准文档/XML(${oldRes.value})不一致`;
      } else if (!oldMatchesXml && newMatchesXml) {
        status = 'OLD_PLATFORM_DIFF';
        note = `基准文档(${oldRes.value || '未检出'})与XML(${xmlVal})有格式差异，目标文档直接输出XML原值(${newRes.value})`;
      } else if (normOld === '' && normNew === '') {
        status = 'BOTH_DIFF';
        note = `基准文档与目标文档均未检出该字段（XML值为 ${xmlVal}），无法判定一致`;
      } else if (normOld !== '' && normOld === normNew) {
        status = 'BOTH_DIFF';
        note = `双版文档抽取内容一致(${oldRes.value})，但与当前XML(${xmlVal})不符，请确认XML是否匹配`;
      } else {
        status = 'BOTH_DIFF';
        note = `双版文档均与XML存在差异：基准=${oldRes.value || '未检出'}，目标=${newRes.value || '未检出'}`;
      }
    } else if (newPages.length > 0) {
      if (newMatchesXml) {
        status = 'NEW_MATCH_XML_ONLY';
        note = '目标文档与数据 XML 核对一致（基准文档未上传，尚不能判定一致）';
      } else {
        status = 'NEW_PLATFORM_ERR';
        note = `目标文档(${newRes.value || '未检出'})与数据 XML(${xmlVal})不一致（基准文档未上传）`;
      }
    } else if (oldPages.length > 0) {
      if (oldMatchesXml) {
        status = 'OLD_MATCH_XML_ONLY';
        note = '基准文档与数据 XML 核对一致（目标文档未上传，尚不能判定一致）';
      } else {
        status = 'OLD_PLATFORM_DIFF';
        note = `基准文档(${oldRes.value || '未检出'})与数据 XML(${xmlVal})存在差异（目标文档未上传）`;
      }
    }

    const page =
      (newPages.length > 0 ? newRes.page : 0) ||
      (oldPages.length > 0 ? oldRes.page : 0) ||
      1;
    const checkId = `CHK-${String(idx + 1).padStart(3, '0')}`;

    checks.push({
      id: checkId,
      fieldKey: spec.fieldKey,
      fieldLabel: spec.fieldLabel,
      xmlXPath: spec.xmlXPath,
      xmlValue: xmlVal,
      oldPdfValue: oldRes.value,
      newPdfValue: newRes.value,
      status,
      severity: spec.severity,
      page,
      note,
    });

    if (
      status === 'NEW_PLATFORM_ERR' ||
      status === 'BOTH_DIFF' ||
      (status === 'OLD_PLATFORM_DIFF' && oldPages.length > 0 && newPages.length > 0)
    ) {
      const diffId = `DIFF-${String(diffs.length + 1).padStart(3, '0')}`;
      diffs.push({
        id: diffId,
        fieldKey: spec.fieldKey,
        fieldLabel: spec.fieldLabel,
        page,
        xmlXPath: spec.xmlXPath,
        xmlValue: xmlVal,
        oldPlatformValue: oldRes.value || xmlVal,
        newPlatformValue: newRes.value,
        severity: status === 'OLD_PLATFORM_DIFF' ? 'minor' : spec.severity,
        category: spec.category,
        bbox: { x: 20, y: 20, w: 30, h: 4 },
        rootCause:
          status === 'OLD_PLATFORM_DIFF'
            ? `基准文档对该字段做了字典/格式转换（${oldRes.value}），而目标文档输出了不同格式（${newRes.value}）。`
            : newRes.value === ''
            ? `目标文档模板未能成功渲染或抽取到字段 ${spec.fieldLabel}（基准文档值为 "${oldRes.value || xmlVal}"），导致对应位置缺失或空白。`
            : `目标文档字段输出异常：基准文档输出 "${oldRes.value}"，但目标文档输出 "${newRes.value}"。`,
        fixRecommendation: `核对目标文档模板字段 ${spec.fieldKey} 的数据源绑定路径，并保持与基准文档一致的字典转换与宽度自适应规则。`,
        impactAnalysis:
          spec.severity === 'blocker'
            ? '致命阻断(Blocker)：核心关键字段在基准文档与目标文档间不一致，直接影响文档准确性与核验结论。'
            : spec.severity === 'major'
            ? '严重缺陷(Major)：核心内容存在明显偏差，建议核实修复。'
            : '轻微格式差异(Minor)：建议对齐基准文档的格式化规范以提升一致性。',
        vtsPatch: `[Field: ${spec.fieldKey}]\nDataSource = "${parsedXml.control.xmlDataSource}"\nXPath = "${spec.xmlXPath}"\nAutoTruncate = False`,
        xslfoPatch: `<fo:block><xsl:value-of select="${spec.xmlXPath}"/></fo:block>`,
        javaPatch: `fieldMap.put("${spec.fieldKey}", xpath.evaluate("${spec.xmlXPath}", doc));`,
      });
    }
  });

  // Also check CashValue table rows if both PDFs and XML have cash values
  if (parsedXml.cashValues.length > 0 && oldPages.length > 0 && newPages.length > 0) {
    const oldAll = oldPages.map((p) => p.fullText).join('\n');
    const newAll = newPages.map((p) => p.fullText).join('\n');
    parsedXml.cashValues.slice(0, 10).forEach((row) => {
      const inOld = oldAll.includes(row.cashValue);
      const inNew = newAll.includes(row.cashValue);
      if (inOld && !inNew) {
        const diffId = `DIFF-${String(diffs.length + 1).padStart(3, '0')}`;
        const pageFound =
          oldPages.find((p) => p.fullText.includes(row.cashValue))?.pageNumber || 3;
        diffs.push({
          id: diffId,
          fieldKey: `CashValueRow${row.years}`,
          fieldLabel: `现金价值表第${row.years}年金额缺失/异常`,
          page: pageFound,
          xmlXPath: `/DATASET/Value/ROW[${row.years}]/CashValue`,
          xmlValue: row.cashValue,
          oldPlatformValue: row.cashValue,
          newPlatformValue: '0.00 / 未检出',
          severity: 'blocker',
          category: 'LOOP_PAGINATION_BUG',
          bbox: { x: 40, y: 40, w: 20, h: 3 },
          rootCause: `目标文档在现金价值表第${row.years}年度未正确输出金额 ${row.cashValue}（基准文档已正常输出），通常由跨页表格循环游标重置或分页截断引起。`,
          fixRecommendation: `检查模板现金价值循环表(Value/ROW)分页属性，关闭分页重置游标(ResetScopeOnPageBreak=False)。`,
          impactAnalysis: '致命阻断(Blocker)：现金价值利益表数据缺失或归零将引发严重退保/理赔法律纠纷。',
          vtsPatch: `[Repeater: CashValueTable]\nXPath = "/DATASET/Value/ROW"\nKeepCursorAlive = True\nResetScopeOnPageBreak = False`,
          xslfoPatch: `<xsl:for-each select="/DATASET/Value/ROW"><fo:table-row>...</fo:table-row></xsl:for-each>`,
          javaPatch: `table.setKeepWithNext(true);`,
        });
      }
    });
  }

  const lineDiffs = computePageLineDiffs(oldPages, newPages, rawXml);

  return { checks, diffs, lineDiffs };
}

/**
 * Computes page-by-page line differences between Old PDF and New PDF
 */
export function computePageLineDiffs(
  oldPages: PdfPageData[],
  newPages: PdfPageData[],
  rawXml: string
): PageLineDiff[] {
  if (oldPages.length === 0 || newPages.length === 0) return [];

  const maxPages = Math.max(oldPages.length, newPages.length);
  const results: PageLineDiff[] = [];

  for (let p = 1; p <= maxPages; p++) {
    const oldLines = oldPages.find((pg) => pg.pageNumber === p)?.lines || [];
    const newLines = newPages.find((pg) => pg.pageNumber === p)?.lines || [];
    const maxLen = Math.max(oldLines.length, newLines.length);

    for (let i = 0; i < maxLen; i++) {
      const o = (oldLines[i] || '').trim();
      const n = (newLines[i] || '').trim();
      if (o === n) continue;

      // Ignore minor whitespace-only diffs
      if (normalizeForMatch(o) === normalizeForMatch(n)) continue;

      let diffType: 'CHANGED' | 'ONLY_OLD' | 'ONLY_NEW' = 'CHANGED';
      if (o && !n) diffType = 'ONLY_OLD';
      else if (!o && n) diffType = 'ONLY_NEW';

      // Check if numbers/tokens from old line exist in XML
      const tokens = o.match(/[A-Za-z0-9.-]{4,}/g) || [];
      const xmlMatched =
        tokens.length > 0 && tokens.some((tok) => rawXml.includes(tok));

      results.push({
        pageNumber: p,
        lineIndex: i + 1,
        oldLine: o,
        newLine: n,
        xmlMatched,
        diffType,
      });
    }
  }

  return results;
}

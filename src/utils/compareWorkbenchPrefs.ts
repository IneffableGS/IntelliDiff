import type { FormatFamily } from '../types/unifiedCompare';

export type StructuredSubformat = 'json' | 'xml' | 'yaml' | 'csv';
export type PasteSubformat = 'txt' | 'json' | 'xml' | 'yaml' | 'csv' | 'md' | 'code';

export interface CompareWorkbenchPrefs {
  textMode: 'strict' | 'normalized' | 'paragraph';
  ignoreWhitespace: boolean;
  ignoreBlankLines: boolean;
  ignoreCase: boolean;
  inlineGranularity: 'word' | 'char';
  structuredSub: StructuredSubformat;
  ignoreKeyOrder: boolean;
  arrayMatchMode: 'positional' | 'by_key' | 'unordered';
  arrayKeyField: string;
  csvPrimaryKey: string;
  xmlIgnoreComments: boolean;
  imageMode: 'visual_content' | 'strict_pixel' | 'aligned_visual' | 'ocr_text';
  pixelThreshold: number;
  ignoreAlpha: boolean;
  mdMode: 'comprehensive' | 'source_only' | 'structural' | 'rendered';
  mdIgnoreFormattingOnly: boolean;
  codeMode: 'ast_structural' | 'standard' | 'ignore_comments' | 'ignore_format';
  codeLang: string;
}

export const DEFAULT_COMPARE_PREFS: CompareWorkbenchPrefs = {
  textMode: 'strict',
  ignoreWhitespace: false,
  ignoreBlankLines: false,
  ignoreCase: false,
  inlineGranularity: 'word',
  structuredSub: 'json',
  ignoreKeyOrder: true,
  arrayMatchMode: 'positional',
  arrayKeyField: 'code',
  csvPrimaryKey: '',
  xmlIgnoreComments: false,
  imageMode: 'visual_content',
  pixelThreshold: 12,
  ignoreAlpha: false,
  mdMode: 'comprehensive',
  mdIgnoreFormattingOnly: false,
  codeMode: 'ast_structural',
  codeLang: 'auto',
};

export const COMPARE_PREFS_STORAGE_KEY = 'intellidiff_compare_params_v1';

export function loadComparePrefs(): CompareWorkbenchPrefs {
  if (typeof window === 'undefined') return { ...DEFAULT_COMPARE_PREFS };
  try {
    const raw = window.localStorage.getItem(COMPARE_PREFS_STORAGE_KEY);
    if (!raw) return { ...DEFAULT_COMPARE_PREFS };
    const parsed = JSON.parse(raw) as Partial<CompareWorkbenchPrefs>;
    return { ...DEFAULT_COMPARE_PREFS, ...parsed };
  } catch {
    return { ...DEFAULT_COMPARE_PREFS };
  }
}

export function saveComparePrefs(prefs: CompareWorkbenchPrefs): void {
  if (typeof window === 'undefined') return;
  try {
    window.localStorage.setItem(COMPARE_PREFS_STORAGE_KEY, JSON.stringify(prefs));
  } catch {
    // ignore storage quota errors
  }
}

const CODE_LANG_EXT: Record<string, { ext: string; mime: string }> = {
  python: { ext: 'py', mime: 'text/x-python' },
  typescript: { ext: 'ts', mime: 'text/typescript' },
  javascript: { ext: 'js', mime: 'text/javascript' },
  java: { ext: 'java', mime: 'text/x-java-source' },
  go: { ext: 'go', mime: 'text/x-go' },
  rust: { ext: 'rs', mime: 'text/x-rust' },
  cpp: { ext: 'cpp', mime: 'text/x-c++src' },
  sql: { ext: 'sql', mime: 'application/sql' },
  html: { ext: 'html', mime: 'text/html' },
  css: { ext: 'css', mime: 'text/css' },
  shell: { ext: 'sh', mime: 'text/x-shellscript' },
  auto: { ext: 'py', mime: 'text/plain' },
};

export function supportsDirectPaste(format: FormatFamily | 'auto'): boolean {
  return format !== 'image' && format !== 'pdf';
}

/**
 * Converts directly pasted content into a standard `File` so it reuses the exact
 * same `/api/v1/compare/detect` and `/api/v1/compare/tasks` backend pipeline,
 * format validation, security guards, and evidence generation.
 */
export function buildPastedFile(params: {
  content: string;
  side: 'baseline' | 'target';
  format: FormatFamily | 'auto';
  structuredSub: StructuredSubformat;
  codeLang: string;
  autoPasteKind?: PasteSubformat;
}): { file: File; resolvedFormat: FormatFamily } {
  const { content, side, format, structuredSub, codeLang, autoPasteKind = 'txt' } = params;
  const prefix = side === 'baseline' ? 'pasted-baseline' : 'pasted-target';

  let effective: FormatFamily = 'text';
  let ext = 'txt';
  let mime = 'text/plain';

  if (format === 'structured_data' || (format === 'auto' && ['json', 'xml', 'yaml', 'csv'].includes(autoPasteKind))) {
    effective = 'structured_data';
    const sub: StructuredSubformat =
      format === 'structured_data' ? structuredSub : (autoPasteKind as StructuredSubformat);
    ext = sub;
    mime =
      sub === 'json'
        ? 'application/json'
        : sub === 'xml'
          ? 'application/xml'
          : sub === 'yaml'
            ? 'application/x-yaml'
            : 'text/csv';
  } else if (format === 'markdown' || (format === 'auto' && autoPasteKind === 'md')) {
    effective = 'markdown';
    ext = 'md';
    mime = 'text/markdown';
  } else if (format === 'code' || (format === 'auto' && autoPasteKind === 'code')) {
    effective = 'code';
    const spec = CODE_LANG_EXT[codeLang] || CODE_LANG_EXT.auto;
    ext = spec.ext;
    mime = spec.mime;
  } else {
    effective = 'text';
    ext = 'txt';
    mime = 'text/plain';
  }

  return {
    file: new File([content], `${prefix}.${ext}`, { type: mime }),
    resolvedFormat: effective,
  };
}

export interface CompareTemplatePreset {
  id: string;
  label: string;
  description: string;
  apply: (prev: CompareWorkbenchPrefs) => CompareWorkbenchPrefs;
}

export function getTemplatesForFormat(format: FormatFamily | 'auto'): CompareTemplatePreset[] {
  switch (format) {
    case 'text':
      return [
        {
          id: 'text-strict',
          label: '严格逐字',
          description: '保留所有空白、空行与大小写',
          apply: (p) => ({
            ...p,
            textMode: 'strict',
            ignoreWhitespace: false,
            ignoreBlankLines: false,
            ignoreCase: false,
            inlineGranularity: 'char',
          }),
        },
        {
          id: 'text-normalized',
          label: '忽略空白与空行',
          description: '聚焦正文文字实质变更',
          apply: (p) => ({
            ...p,
            textMode: 'normalized',
            ignoreWhitespace: true,
            ignoreBlankLines: true,
            ignoreCase: false,
            inlineGranularity: 'word',
          }),
        },
        {
          id: 'text-paragraph',
          label: '条款段落比对',
          description: '按段落重排与块移动识别',
          apply: (p) => ({
            ...p,
            textMode: 'paragraph',
            ignoreWhitespace: true,
            ignoreBlankLines: true,
            inlineGranularity: 'word',
          }),
        },
      ];
    case 'structured_data':
      return [
        {
          id: 'struct-json-semantic',
          label: 'JSON 语义比对',
          description: '忽略键序，按主键对齐数组',
          apply: (p) => ({
            ...p,
            structuredSub: 'json',
            ignoreKeyOrder: true,
            arrayMatchMode: 'by_key',
            arrayKeyField: p.arrayKeyField || 'code',
          }),
        },
        {
          id: 'struct-csv-pk',
          label: 'CSV 主键对账',
          description: '严格字符串保真，按主键列对齐',
          apply: (p) => ({
            ...p,
            structuredSub: 'csv',
            csvPrimaryKey: p.csvPrimaryKey || 'policy_code',
          }),
        },
        {
          id: 'struct-xml-clean',
          label: 'XML 忽略注释',
          description: '聚焦节点与属性变更，忽略注释',
          apply: (p) => ({
            ...p,
            structuredSub: 'xml',
            xmlIgnoreComments: true,
          }),
        },
      ];
    case 'image':
      return [
        {
          id: 'img-visual',
          label: '视觉内容巡检',
          description: '过滤轻微压缩噪点（阈值 12）',
          apply: (p) => ({ ...p, imageMode: 'visual_content', pixelThreshold: 12, ignoreAlpha: false }),
        },
        {
          id: 'img-strict',
          label: '严格像素核对',
          description: '零容差逐像素比对（阈值 0）',
          apply: (p) => ({ ...p, imageMode: 'strict_pixel', pixelThreshold: 0, ignoreAlpha: false }),
        },
      ];
    case 'markdown':
      return [
        {
          id: 'md-full',
          label: '三层全量核验',
          description: '源码 + AST 结构 + 安全渲染',
          apply: (p) => ({ ...p, mdMode: 'comprehensive', mdIgnoreFormattingOnly: false }),
        },
        {
          id: 'md-substantive',
          label: '仅看实质内容',
          description: '折叠纯 Markdown 语法格式差异',
          apply: (p) => ({ ...p, mdMode: 'comprehensive', mdIgnoreFormattingOnly: true }),
        },
      ];
    case 'code':
      return [
        {
          id: 'code-ast',
          label: 'AST 语义审查',
          description: '识别函数签名、控制流与逻辑变更',
          apply: (p) => ({ ...p, codeMode: 'ast_structural' }),
        },
        {
          id: 'code-no-comments',
          label: '忽略注释变更',
          description: '过滤注释行，专注可执行代码',
          apply: (p) => ({ ...p, codeMode: 'ignore_comments' }),
        },
      ];
    default:
      return [];
  }
}

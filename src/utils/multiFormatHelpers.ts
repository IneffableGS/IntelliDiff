import type {
  FormatFamily,
  UnifiedComparisonResult,
  UnifiedDifference,
  UnifiedVerdict,
} from '../types/unifiedCompare';

export const FORMAT_MAX_BYTES: Record<FormatFamily | 'auto', number> = {
  auto: 40 * 1024 * 1024,
  pdf: 40 * 1024 * 1024,
  image: 40 * 1024 * 1024,
  text: 20 * 1024 * 1024,
  markdown: 20 * 1024 * 1024,
  structured_data: 20 * 1024 * 1024,
  code: 20 * 1024 * 1024,
};

export function formatFileSize(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes < 0) return '0 B';
  if (bytes < 1024) return `${Math.round(bytes)} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

export function formatDurationMs(ms: number | null | undefined): string {
  if (typeof ms !== 'number' || !Number.isFinite(ms) || ms < 0) return '—';
  if (ms < 1000) return `${Math.round(ms)}ms`;
  const totalSec = ms / 1000;
  if (totalSec < 60) return `${totalSec.toFixed(1)}s`;
  const mins = Math.floor(totalSec / 60);
  const secs = Math.round(totalSec % 60);
  return `${mins}m ${secs}s`;
}

export function validateCompareFile(
  file: Pick<File, 'name' | 'size'>,
  format: FormatFamily | 'auto'
): string | null {
  if (!file || !file.name) {
    return '无效文件，请重新选择';
  }
  const maxBytes = FORMAT_MAX_BYTES[format] ?? 20 * 1024 * 1024;
  if (file.size > maxBytes) {
    return `文件「${file.name}」大小为 ${formatFileSize(file.size)}，超出当前格式上限（${formatFileSize(maxBytes)}）`;
  }
  return null;
}

const CATEGORY_LABELS: Record<string, string> = {
  text: '文本',
  line: '行变更',
  block_move: '块移动',
  encoding: '编码/换行',
  code: '代码',
  code_ast: 'AST 语义',
  ast: 'AST 语义',
  symbol: '符号变更',
  signature: '签名变更',
  control_flow: '控制流',
  import: '依赖导入',
  syntax: '语法降级',
  image: '图像像素',
  pixel: '像素差异',
  pixel_region: '局部图像',
  dimension: '尺寸变更',
  metadata: '元信息',
  ocr: '图文 OCR',
  markdown: 'Markdown',
  markdown_ast: '结构块',
  heading: '标题结构',
  table: '表格',
  link: '链接',
  security: '安全防护',
  xss: 'XSS 过滤',
  structured: '结构化数据',
  structured_data: '结构节点',
  schema: '字段结构',
  value: '字段值',
  type: '数据类型',
  csv_row: '表格行',
  csv_cell: '单元格',
  csv_column: '列结构',
  duplicate_key: '重复键风险',
  formula: '公式风险',
  xml_attr: 'XML 属性',
  xml_node: 'XML 节点',
  yaml_doc: 'YAML 文档',
};

const CHANGE_TYPE_LABELS: Record<string, string> = {
  added: '新增',
  insert: '新增',
  removed: '删除',
  delete: '删除',
  deleted: '删除',
  modified: '修改',
  replace: '替换',
  replaced: '替换',
  moved: '移动',
  renamed: '重命名',
  type_changed: '类型变更',
  value_changed: '值变更',
  signature_changed: '签名变更',
  logic_changed: '逻辑变更',
  control_flow_changed: '控制流变更',
  formatting_only: '仅格式变更',
  source_only_changed: '仅源码格式变更',
  dimension_mismatch: '尺寸不一致',
  pixel_diff: '像素差异',
  degraded: '降级提示',
  warning: '风险提示',
};

export function translateDiffCategory(category: string | undefined): string {
  if (!category) return '未分类';
  const key = category.trim().toLowerCase();
  return CATEGORY_LABELS[key] || category;
}

export function translateChangeType(changeType: string | undefined): string {
  if (!changeType) return '变更';
  const key = changeType.trim().toLowerCase();
  return CHANGE_TYPE_LABELS[key] || changeType;
}

export function getVerdictStyleTokens(verdict: UnifiedVerdict | string): {
  textCls: string;
  badgeCls: string;
  panelCls: string;
} {
  switch (verdict) {
    case 'PASS':
      return {
        textCls: 'text-success',
        badgeCls: 'wb-badge wb-badge-success',
        panelCls: 'border-success-line bg-success-soft/65 text-ink-900',
      };
    case 'FAIL':
      return {
        textCls: 'text-danger',
        badgeCls: 'wb-badge wb-badge-danger',
        panelCls: 'border-danger-line bg-danger-soft/70 text-ink-900',
      };
    case 'REVIEW_REQUIRED':
    case 'NEEDS_REVIEW':
    case 'INCOMPLETE':
    default:
      return {
        textCls: 'text-danger',
        badgeCls: 'wb-badge wb-badge-warning',
        panelCls: 'border-danger-line bg-danger-soft/45 text-ink-900',
      };
  }
}

export interface CodeToken {
  text: string;
  kind: 'plain' | 'comment' | 'string' | 'number' | 'keyword';
}

const CODE_KEYWORDS = new Set([
  // Python
  'def', 'async', 'await', 'class', 'return', 'if', 'elif', 'else', 'for', 'while', 'try', 'except', 'finally', 'import', 'from', 'as', 'with', 'pass', 'raise', 'yield', 'lambda', 'None', 'True', 'False', 'in', 'is', 'and', 'or', 'not',
  // JS / TS / Java / Go / Rust / C++
  'function', 'const', 'let', 'var', 'export', 'default', 'interface', 'type', 'enum', 'extends', 'implements', 'new', 'throw', 'catch', 'switch', 'case', 'break', 'continue', 'public', 'private', 'protected', 'static', 'final', 'void', 'int', 'string', 'boolean', 'struct', 'fn', 'pub', 'impl', 'match', 'use', 'mod', 'func', 'package', 'defer', 'go', 'null', 'undefined', 'true', 'false', 'typeof', 'instanceof', 'readonly',
  // SQL
  'SELECT', 'FROM', 'WHERE', 'JOIN', 'LEFT', 'RIGHT', 'INNER', 'OUTER', 'ON', 'GROUP', 'BY', 'ORDER', 'HAVING', 'INSERT', 'INTO', 'VALUES', 'UPDATE', 'SET', 'DELETE', 'CREATE', 'ALTER', 'DROP', 'TABLE', 'INDEX', 'VIEW', 'AND', 'OR', 'NOT', 'AS', 'CASE', 'WHEN', 'THEN', 'END', 'LIMIT', 'DISTINCT',
]);

function buildCodeTokenRegex(language: string): RegExp {
  const lang = (language || '').trim().toLowerCase();
  const commentParts: string[] = [];
  if (lang === 'python' || lang === 'py' || lang === 'shell' || lang === 'bash' || lang === 'sh' || lang === 'yaml') {
    commentParts.push('#.*$');
  } else if (lang === 'sql') {
    commentParts.push('--.*$', '\\/\\*[\\s\\S]*?\\*\\/');
  } else if (lang === 'html' || lang === 'xml') {
    commentParts.push('<!--[\\s\\S]*?-->');
  } else if (lang === 'css') {
    commentParts.push('\\/\\*[\\s\\S]*?\\*\\/');
  } else {
    // JS, TS, Java, Go, Rust, C, C++ and default C-family
    commentParts.push('\\/\\/.*$', '\\/\\*[\\s\\S]*?\\*\\/');
  }
  const commentGroup = commentParts.join('|');
  const pattern = `("(?:\\\\.|[^"\\\\])*"|'(?:\\\\.|[^'\\\\])*'|\`(?:\\\\.|[^\`\\\\])*\`|${commentGroup}|\\b\\d+(?:\\.\\d+)?\\b|\\b[A-Za-z_][A-Za-z0-9_]*\\b)`;
  return new RegExp(pattern, 'g');
}

/**
 * Language-aware single-line code tokenizer.
 * Avoids false comment matches such as `i--` in JS/C++ or `#id` in CSS.
 */
export function tokenizeCodeLine(text: string, language: string): CodeToken[] {
  if (!text) return [];
  const lang = (language || '').trim().toLowerCase();
  const re = buildCodeTokenRegex(lang);
  const tokens: CodeToken[] = [];
  let last = 0;
  let match: RegExpExecArray | null;
  while ((match = re.exec(text)) !== null) {
    if (match.index > last) {
      tokens.push({ text: text.slice(last, match.index), kind: 'plain' });
    }
    const tok = match[0];
    let kind: CodeToken['kind'] = 'plain';
    if (
      tok.startsWith('//') ||
      tok.startsWith('/*') ||
      tok.startsWith('<!--') ||
      ((lang === 'python' || lang === 'py' || lang === 'shell' || lang === 'bash' || lang === 'sh') && tok.startsWith('#')) ||
      (lang === 'sql' && tok.startsWith('--'))
    ) {
      kind = 'comment';
    } else if (tok.startsWith('"') || tok.startsWith("'") || tok.startsWith('`')) {
      kind = 'string';
    } else if (/^\d/.test(tok)) {
      kind = 'number';
    } else if (
      CODE_KEYWORDS.has(tok) ||
      (lang === 'sql' && CODE_KEYWORDS.has(tok.toUpperCase()))
    ) {
      kind = 'keyword';
    }
    tokens.push({ text: tok, kind });
    last = match.index + tok.length;
  }
  if (last < text.length) {
    tokens.push({ text: text.slice(last), kind: 'plain' });
  }
  return tokens;
}

export function resolveCsvFocusPage(
  rows: ReadonlyArray<{ recordKey: string; baselineRow: number | null; targetRow: number | null }>,
  targetRecordKey: string | null | undefined,
  targetRowIndex: number | null | undefined,
  pageSize: number
): { rowIndex: number; page: number } | null {
  if (!rows.length || pageSize <= 0) return null;
  const idx = rows.findIndex((row) => {
    if (targetRecordKey && row.recordKey === targetRecordKey) return true;
    if (
      targetRowIndex != null &&
      (row.baselineRow === targetRowIndex || row.targetRow === targetRowIndex)
    ) {
      return true;
    }
    return false;
  });
  if (idx < 0) return null;
  return {
    rowIndex: idx,
    page: Math.floor(idx / pageSize),
  };
}

export function findMatchingDiffForLine(
  differences: ReadonlyArray<UnifiedDifference>,
  line: number
): UnifiedDifference | null {
  return (
    differences.find((d) => {
      const start = d.location?.lineStart;
      const end = d.location?.lineEnd ?? start;
      if (start == null) return false;
      return line >= start && line <= (end ?? start);
    }) ?? null
  );
}

export function findMatchingDiffForBbox(
  differences: ReadonlyArray<UnifiedDifference>,
  bbox: number[]
): UnifiedDifference | null {
  if (bbox.length !== 4) return null;
  return (
    differences.find((d) => {
      const b = d.location?.bbox;
      return (
        Array.isArray(b) &&
        b.length === 4 &&
        Math.abs(b[0] - bbox[0]) < 2 &&
        Math.abs(b[1] - bbox[1]) < 2
      );
    }) ?? null
  );
}

export function buildUnifiedJsonScopePayload(
  result: UnifiedComparisonResult,
  scope: 'full' | 'summary' | 'differences' | 'coverage'
): unknown {
  if (scope === 'summary') {
    return {
      taskId: result.taskId,
      formatFamily: result.formatFamily,
      engineId: result.engineId,
      engineVersion: result.engineVersion,
      verdict: result.verdict,
      verdictLabel: result.verdictLabel,
      statement: result.statement,
      baselineArtifact: result.baselineArtifact,
      targetArtifact: result.targetArtifact,
      summary: result.summary,
    };
  }
  if (scope === 'differences') {
    return {
      taskId: result.taskId,
      count: result.differences.length,
      differences: result.differences,
    };
  }
  if (scope === 'coverage') {
    return {
      taskId: result.taskId,
      coverage: result.coverage,
    };
  }
  // Omit huge base64 image URIs in JSON viewer preview to keep rendering fast
  if (result.formatFamily === 'image' && result.extensions.image?.payload) {
    const imgPayload = result.extensions.image.payload;
    return {
      ...result,
      extensions: {
        ...result.extensions,
        image: {
          ...result.extensions.image,
          payload: {
            ...imgPayload,
            baselineDataUri: imgPayload.baselineDataUri ? '[base64-image-omitted]' : null,
            targetDataUri: imgPayload.targetDataUri ? '[base64-image-omitted]' : null,
            heatmapDataUri: imgPayload.heatmapDataUri ? '[base64-image-omitted]' : null,
          },
        },
      },
    };
  }
  return result;
}

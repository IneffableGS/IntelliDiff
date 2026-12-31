import { ThreeWayFieldCheck, ThreeWayStatus, VerificationRecord } from '../types/contract';
import {
  DIFF_TYPE_LABEL,
  DocumentTypeOption,
  PdfCompareDiff,
  PdfCompareDiffType,
  PdfCompareTask,
  PdfDocumentProfileOption,
  PdfVerificationMode,
  PdfVisualPage,
} from '../types/pdfCompare';

export const DOCUMENT_TYPE_LABELS: Record<DocumentTypeOption | string, string> = {
  auto: '自动识别',
  policy_contract: '电子保单',
  product_manual: '产品说明书',
  generic_doc: '通用文档',
};

export const VERIFICATION_MODE_LABELS: Record<PdfVerificationMode | string, string> = {
  tolerant: '容错兼容',
  strict: '严格核验',
};

export const DOCUMENT_PROFILE_LABELS: Record<PdfDocumentProfileOption | string, string> = {
  none: '无固定纸型',
  insurance_policy_b5_landscape: 'ISO B5 横版保单 (250×176mm)',
  a4_portrait: 'ISO A4 竖版 (210×297mm)',
  a4_landscape: 'ISO A4 横版 (297×210mm)',
  product_manual: '产品说明书规范',
  policy_endorsement: '保险批单规范',
};

export const COVERAGE_STATUS_LABEL: Record<string, string> = {
  verified: '已核验',
  partially_verified: '部分核验',
  partial_gm: '部分核验（含缺口）',
  partial: '部分核验',
  skipped_by_mode: '按模式跳过',
  degraded: '已降级',
  unverified: '未核验',
  not_present: '无该对象',
  not_needed: '无需执行',
  not_run: '未执行',
  pending: '待处理',
  failed: '失败',
  skipped: '已跳过',
  error: '异常',
};

export const LLM_ASSIST_STATUS_LABEL: Record<string, string> = {
  completed: '已完成（只读辅助）',
  disabled_by_setting: '全局设置已关闭',
  disabled_by_task: '本次任务已关闭',
  skipped_no_complex_diffs: '无复杂差异已跳过',
  degraded_unconfigured: '未配置大模型（已平滑降级）',
  degraded_timeout: '模型超时（已平滑降级）',
  degraded_error: '调用异常（已平滑降级）',
  skipped: '已跳过',
};

/**
 * Resolve visual heatmap pair strictly for the exact currently paired pages.
 * Fixes V-10 by never falling back to `visualPages[0]` or mismatched page pairs.
 */
export function resolveHeatmapPair(
  visualPages: PdfVisualPage[] | undefined,
  currentPage: number,
  shownRightPage: number,
): PdfVisualPage | null {
  if (!visualPages || visualPages.length === 0) return null;
  return (
    visualPages.find(
      (item) => item.oldPage === currentPage && item.newPage === shownRightPage,
    ) ?? null
  );
}

/**
 * Fixes V-13: when authoritative backend engine results are available,
 * never merge local heuristic page-comparison element diffs into changeCards.
 */
export type EnginePhase = 'idle' | 'running' | 'succeeded' | 'failed' | 'cancelled';

export function shouldIncludeLocalComparisonDiffs(
  enginePhase: EnginePhase,
  engineTask: PdfCompareTask | null | undefined,
): boolean {
  return !(enginePhase === 'succeeded' && Boolean(engineTask));
}

/**
 * Whether the sidebar may render concrete diff cards.
 * Search box and category filters stay visible even before comparison finishes;
 * the card list and empty-result copy wait until both deterministic comparison
 * and the AI base fallback verification have settled.
 */
export function shouldShowSidebarDiffPanel(
  enginePhase: EnginePhase,
  engineTask: PdfCompareTask | null | undefined,
): boolean {
  if (enginePhase !== 'succeeded' || !engineTask) return false;
  const llmStatus = engineTask.llmAssist?.status;
  if (llmStatus === 'pending' || llmStatus === 'running') return false;
  return true;
}

export function isInformationalDiff(diff: Pick<PdfCompareDiff, 'risk' | 'evidence'>): boolean {
  return diff.risk === 'low' && Boolean(diff.evidence?.informational);
}

export function formatDiffTypeLabel(diffType: PdfCompareDiffType | string): string {
  return DIFF_TYPE_LABEL[diffType as PdfCompareDiffType] || String(diffType || '未分类');
}

const RAW_HEX_HASH_RE = /^[0-9a-f]{8,64}$/i;
const PAGE_DIMENSION_TEXT_RE = /^\d+(?:\.\d+)?\s*[x×]\s*\d+(?:\.\d+)?$/i;
export const LAYOUT_SHIFT_KINDS = new Set([
  'position',
  'visual_shift',
  'global_margin_shift',
  'anchor_band_shift',
  'image_shift',
  'table_pagination_shift',
  'font',
  'color',
  'style',
  'formatting',
  'whitespace',
  'page_geometry',
]);

/**
 * Return true when a diff represents pure layout/coordinate shift (版式位移)
 * or font/format styling change (版式与字体格式差异), neither of which is
 * treated as a business difference or displayed in the UI.
 * Content differences and pdf_object integrity issues (e.g. font_encoding_cmap)
 * are always preserved.
 */
export function isLayoutShiftDiff(
  diff: Pick<PdfCompareDiff, 'diffType' | 'evidence'>,
): boolean {
  const dtype = String(diff.diffType || '').trim().toLowerCase();
  if (dtype !== 'layout' && dtype !== 'technical') return false;
  const kind = String(diff.evidence?.kind || '').trim().toLowerCase();
  return LAYOUT_SHIFT_KINDS.has(kind);
}

const WHOLE_PAGE_TECH_KINDS = new Set([
  'global_margin_shift',
  'visual_shift',
  'page_geometry',
  'dense_drawing_mismatch',
  'metadata',
  'digital_signature',
]);

/**
 * Determine whether a highlight box is oversized (>50% of page area) or represents a
 * whole-page/technical diff that must NEVER paint a red translucent overlay across the page.
 */
export function isOversizedOrWholePageHighlight(
  box: { w: number; h: number } | null | undefined,
  diff?: Pick<PdfCompareDiff, 'diffType' | 'evidence'> | null,
): boolean {
  if (box) {
    const areaRatio = (Math.max(0, box.w) * Math.max(0, box.h)) / 10000;
    if (areaRatio > 0.5) return true;
  }
  if (!diff) return false;
  if (diff.diffType === 'technical') return true;
  const kind = String(diff.evidence?.kind || '');
  return WHOLE_PAGE_TECH_KINDS.has(kind);
}

export function hasDiffPdfAnchor(
  diff: Pick<
    PdfCompareDiff,
    'oldBBox' | 'newBBox' | 'oldCharBBoxes' | 'newCharBBoxes' | 'oldExtraBoxes' | 'newExtraBoxes'
  >,
): boolean {
  return Boolean(
    diff.oldBBox ||
      diff.newBBox ||
      (diff.oldCharBBoxes && diff.oldCharBBoxes.length > 0) ||
      (diff.newCharBBoxes && diff.newCharBBoxes.length > 0) ||
      (diff.oldExtraBoxes && diff.oldExtraBoxes.length > 0) ||
      (diff.newExtraBoxes && diff.newExtraBoxes.length > 0),
  );
}

/**
 * Hide PDF metadata and PDF page-geometry (dimensions) diffs in the sidebar for Product Manuals.
 */
export function shouldHideSidebarDiffForDocumentType(
  diff: Pick<PdfCompareDiff, 'diffType' | 'method' | 'oldText' | 'newText' | 'evidence'>,
  documentType?: DocumentTypeOption | string | null,
): boolean {
  if (documentType !== 'product_manual') return false;
  const kind = String(diff.evidence?.kind || '');
  const method = String(diff.method || '');
  const policyCategory = String(diff.evidence?.policyCategory || '');
  // 1) PDF metadata diffs
  if (
    kind === 'metadata' ||
    method === 'pymupdf-object-metadata' ||
    policyCategory === 'manual_pdf_metadata'
  ) {
    return true;
  }
  // 2) PDF page structure / dimensions diffs
  if (
    kind === 'page_geometry' ||
    method === 'pymupdf-object-geometry' ||
    policyCategory === 'manual_page_geometry'
  ) {
    return true;
  }
  if (diff.diffType === 'page_structure') {
    if (diff.evidence && 'boxChanges' in diff.evidence) return true;
    const oldTrim = String(diff.oldText || '').trim();
    const newTrim = String(diff.newText || '').trim();
    if (oldTrim && newTrim && PAGE_DIMENSION_TEXT_RE.test(oldTrim) && PAGE_DIMENSION_TEXT_RE.test(newTrim)) {
      return true;
    }
  }
  return false;
}

/**
 * Prevent ghost cards whose baseline & candidate texts are both empty and have no PDF highlight anchor,
 * as well as redundant unanchored split/merge structural markers already expanded by Global Reflow.
 */
export function shouldHideEmptyUnanchoredDiff(
  diff: Pick<
    PdfCompareDiff,
    'oldBBox' | 'newBBox' | 'oldCharBBoxes' | 'newCharBBoxes' | 'oldExtraBoxes' | 'newExtraBoxes' | 'evidence'
  >,
  formattedOldText: string,
  formattedNewText: string,
): boolean {
  const hasAnchor = hasDiffPdfAnchor(diff);
  const kind = String(diff.evidence?.kind || '');
  if (
    (kind === 'split_candidate' || kind === 'merge_candidate') &&
    !hasAnchor &&
    Boolean(diff.evidence?.reflowCovered)
  ) {
    return true;
  }
  if (
    kind === 'uncertain' &&
    !hasAnchor &&
    Boolean(diff.evidence?.reflowCovered) &&
    Boolean(diff.evidence?.reflowVerified)
  ) {
    return true;
  }
  return !formattedOldText.trim() && !formattedNewText.trim() && !hasAnchor;
}

const PROTECTED_LAYOUT_KINDS = new Set([
  'text_overlap_accident',
  'text_clipping_overflow',
  'column_order',
  'row_order',
]);

const PROTECTED_STYLE_DEGRADATIONS = new Set([
  'emphasis_color_lost',
  'emphasis_color_added',
  'emphasis_bold_lost',
  'font_size_jump',
]);

function normalizeTextForContentEquality(text: string): string {
  return String(text || '')
    .replace(/[\u200B-\u200D\uFEFF\uFFFF]/g, '')
    .replace(/\s+/g, '')
    .trim();
}

/**
 * Hide non-substantive sidebar diffs whose baseline and target contents are identical
 * (ignoring whitespace/kerning, e.g. `保险单` vs `保险单`, `2 页` vs `2页`), such as
 * pure coordinate-shift `layout(position)` / non-inverted `relocated_clause` / low-risk benign
 * `technical(font|color)` entries.
 *
 * Strictly preserves:
 * - all graphic, QR, PDF object, page structure, and undetermined diffs;
 * - layout-health defects (`text_overlap_accident`, `text_clipping_overflow`), column/row order changes,
 *   inverted clause order (`orderInverted`), and high-risk layout findings;
 * - medium/high-risk style degradations (`emphasis_color_lost`, `emphasis_bold_lost`, `font_size_jump`).
 */
export function shouldHideSameContentNonSubstantiveDiff(
  diff: Pick<PdfCompareDiff, 'diffType' | 'risk' | 'oldText' | 'newText' | 'evidence'>,
  formattedOldText: string,
  formattedNewText: string,
): boolean {
  const oldNorm = normalizeTextForContentEquality(formattedOldText);
  const newNorm = normalizeTextForContentEquality(formattedNewText);
  if (!oldNorm || !newNorm || oldNorm !== newNorm) {
    return false;
  }

  const dtype = String(diff.diffType || '');
  const kind = String(diff.evidence?.kind || '');
  const risk = String(diff.risk || 'low');
  const styleDeg = String(diff.evidence?.styleDegradation || '');

  if (
    dtype === 'graphic' ||
    dtype === 'qr' ||
    dtype === 'pdf_object' ||
    dtype === 'page_structure' ||
    dtype === 'undetermined'
  ) {
    return false;
  }

  if (dtype === 'layout') {
    if (risk === 'high') return false;
    if (PROTECTED_LAYOUT_KINDS.has(kind)) return false;
    if (Boolean(diff.evidence?.orderInverted)) return false;
    return true;
  }

  if (dtype === 'technical') {
    if (risk === 'high' || risk === 'medium') return false;
    if (PROTECTED_STYLE_DEGRADATIONS.has(styleDeg)) return false;
    return true;
  }

  if (dtype === 'text' || dtype === 'business_content' || dtype === 'numeric' || dtype === 'table_data') {
    return true;
  }

  return false;
}

const RISK_PRIORITY: Record<string, number> = {
  high: 3,
  medium: 2,
  low: 1,
};

function boxesCoLocated(
  a: { x: number; y: number; w: number; h: number } | null | undefined,
  b: { x: number; y: number; w: number; h: number } | null | undefined,
): boolean {
  if (!a || !b) return !a && !b;
  const ax = a.x + a.w / 2;
  const ay = a.y + a.h / 2;
  const bx = b.x + b.w / 2;
  const by = b.y + b.h / 2;
  return Math.abs(ax - bx) <= 1.5 && Math.abs(ay - by) <= 1.5;
}

/**
 * Filter and deduplicate engine diffs for sidebar display and headline count while preserving
 * genuinely distinct substantive diffs located at different coordinates on the same page.
 */
export function filterSidebarEngineDiffs<
  T extends Pick<
    PdfCompareDiff,
    | 'diffType'
    | 'risk'
    | 'method'
    | 'oldPage'
    | 'newPage'
    | 'oldText'
    | 'newText'
    | 'oldBBox'
    | 'newBBox'
    | 'oldCharBBoxes'
    | 'newCharBBoxes'
    | 'oldExtraBoxes'
    | 'newExtraBoxes'
    | 'evidence'
  >,
>(
  diffs: T[],
  documentType?: DocumentTypeOption | string | null,
  verificationMode?: PdfVerificationMode | string | null,
): T[] {
  const isStrictTask = String(verificationMode || '').trim().toLowerCase() === 'strict';
  const kept: Array<{
    diff: T;
    oldNorm: string;
    newNorm: string;
  }> = [];

  for (const diff of diffs) {
    const isStrictDiff = isStrictTask || Boolean(diff.evidence?.strictMode);
    if (!isStrictDiff && isLayoutShiftDiff(diff)) continue;
    if (!isStrictDiff && shouldHideSidebarDiffForDocumentType(diff, documentType)) continue;
    const oldText = formatReadableDiffText(diff, 'old');
    const newText = formatReadableDiffText(diff, 'new');
    if (shouldHideEmptyUnanchoredDiff(diff, oldText, newText)) continue;
    if (!isStrictDiff && shouldHideSameContentNonSubstantiveDiff(diff, oldText, newText)) continue;

    const oldNorm = normalizeTextForContentEquality(oldText);
    const newNorm = normalizeTextForContentEquality(newText);
    const dupIdx = kept.findIndex(({ diff: prev, oldNorm: pOld, newNorm: pNew }) => {
      if (
        (prev.oldPage ?? null) !== (diff.oldPage ?? null) ||
        (prev.newPage ?? null) !== (diff.newPage ?? null) ||
        prev.diffType !== diff.diffType ||
        (isStrictDiff && String(prev.evidence?.kind || '') !== String(diff.evidence?.kind || '')) ||
        pOld !== oldNorm ||
        pNew !== newNorm
      ) {
        return false;
      }
      return (
        boxesCoLocated(prev.oldBBox, diff.oldBBox) &&
        boxesCoLocated(prev.newBBox, diff.newBBox)
      );
    });

    if (dupIdx >= 0) {
      const prevRank = RISK_PRIORITY[String(kept[dupIdx].diff.risk || 'low')] ?? 1;
      const curRank = RISK_PRIORITY[String(diff.risk || 'low')] ?? 1;
      if (curRank > prevRank) {
        kept[dupIdx] = { diff, oldNorm, newNorm };
      }
      continue;
    }

    kept.push({ diff, oldNorm, newNorm });
  }

  return kept.map((entry) => entry.diff);
}

function formatPageRangeLabel(pagesRaw: unknown, fallbackPage?: number | null): string {
  const nums = Array.isArray(pagesRaw)
    ? Array.from(new Set(pagesRaw.map((p) => Number(p)).filter((n) => Number.isFinite(n) && n > 0))).sort(
        (a, b) => a - b,
      )
    : [];
  if (nums.length === 0 && typeof fallbackPage === 'number' && fallbackPage > 0) {
    nums.push(fallbackPage);
  }
  if (nums.length === 0) return '';
  if (nums.length === 1) return `第 ${nums[0]} 页`;
  const contiguous = nums.every((n, idx) => idx === 0 || n === nums[idx - 1] + 1);
  if (contiguous) return `第 ${nums[0]}–${nums[nums.length - 1]} 页`;
  return `第 ${nums.join('、')} 页`;
}

function describeBoxRegion(box: { x: number; y: number; w: number; h: number } | null | undefined): string {
  if (!box) return '';
  const cx = box.x + box.w / 2;
  const cy = box.y + box.h / 2;
  const vPos = cy < 33 ? '上部' : cy > 67 ? '下部' : '中部';
  const hPos = cx < 33 ? '左侧' : cx > 67 ? '右侧' : '居中';
  return `页面${hPos}${vPos}`;
}

/**
 * Format diff card text for business reviewers so raw SHA256 hex prefixes (e.g. `1e617c9eae29`)
 * and empty structural page-match records are always rendered with readable Chinese descriptions.
 */
export function formatReadableDiffText(
  diff: Pick<
    PdfCompareDiff,
    'diffType' | 'oldText' | 'newText' | 'oldBBox' | 'newBBox' | 'evidence'
  > & { oldPage?: number | null; newPage?: number | null },
  side: 'old' | 'new',
): string {
  const raw = String(side === 'old' ? diff.oldText || '' : diff.newText || '').trim();
  const kind = String(diff.evidence?.kind || '');
  const box = side === 'old' ? diff.oldBBox || diff.newBBox : diff.newBBox || diff.oldBBox;
  const sideLabel = side === 'old' ? '基准版' : '候选版';
  const region = describeBoxRegion(box);

  if (kind === 'image_content' || (diff.diffType === 'graphic' && RAW_HEX_HASH_RE.test(raw))) {
    const loc = region ? `（${sideLabel} · ${region}）` : `（${sideLabel}）`;
    return `局部图像内容存在差异${loc}`;
  }

  if (RAW_HEX_HASH_RE.test(raw) && (diff.diffType === 'graphic' || diff.diffType === 'technical')) {
    return region ? `局部视觉指纹不一致（${sideLabel} · ${region}）` : `局部视觉指纹不一致（${sideLabel}）`;
  }

  if (kind === 'visual_content' && raw) {
    const loc = region ? ` · ${region}` : '';
    return `局部渲染图像差异（${raw}${loc}）`;
  }

  if (!raw) {
    if (kind === 'split_candidate') {
      const label = formatPageRangeLabel(
        side === 'old' ? diff.evidence?.oldPages : diff.evidence?.newPages,
        side === 'old' ? diff.oldPage : diff.newPage,
      );
      if (label) return side === 'old' ? `${label}（跨页拆分源页）` : `${label}（跨页拆分对应页）`;
    } else if (kind === 'merge_candidate') {
      const label = formatPageRangeLabel(
        side === 'old' ? diff.evidence?.oldPages : diff.evidence?.newPages,
        side === 'old' ? diff.oldPage : diff.newPage,
      );
      if (label) return side === 'old' ? `${label}（跨页合并源页）` : `${label}（跨页合并对应页）`;
    } else if (kind === 'uncertain') {
      const label = formatPageRangeLabel(
        side === 'old' ? diff.evidence?.oldPages : diff.evidence?.newPages,
        side === 'old' ? diff.oldPage : diff.newPage,
      );
      const cands = Array.isArray(diff.evidence?.topCandidates)
        ? (diff.evidence?.topCandidates as Array<Record<string, unknown>>)
            .slice(0, 3)
            .filter((c) => c && c.newPage != null)
            .map((c) => `P.${c.newPage}(${Number(c.score ?? 0).toFixed(2)})`)
            .join('、')
        : '';
      if (label) {
        return cands
          ? `${label}（页码映射存在未解歧义，候选：${cands}）`
          : `${label}（页码映射存在未解歧义，需人工复核）`;
      }
    } else if (kind === 'unreadable') {
      const label = formatPageRangeLabel(
        side === 'old' ? diff.evidence?.oldPages : diff.evidence?.newPages,
        side === 'old' ? diff.oldPage : diff.newPage,
      );
      if (label) return `${label}（页面不可读或解析异常）`;
    } else if (kind === 'reordered') {
      const mapping = diff.evidence?.mapping;
      if (Array.isArray(mapping) && mapping.length > 0) {
        const key = side === 'old' ? 'oldPage' : 'newPage';
        const seq = mapping
          .slice(0, 12)
          .map((item) => `P.${(item as Record<string, unknown>)[key]}`)
          .join(' → ');
        const suffix = mapping.length > 12 ? ' …' : '';
        return `${side === 'old' ? '基准页序' : '候选页序'}：${seq}${suffix}`;
      }
    } else if (kind === 'missing' && side === 'old' && diff.oldPage) {
      return `第 ${diff.oldPage} 页（空白或纯图像页，候选版缺失该页）`;
    } else if (kind === 'added' && side === 'new' && diff.newPage) {
      return `第 ${diff.newPage} 页（空白或纯图像页，基准版无此页）`;
    }
  }

  return raw;
}

export interface CompareVerdictDisplay {
  label: string;
  cls: string;
  toneText: string;
}

/**
 * Resolve top-level comparison verdict copy purely in terms of whether the two PDFs are consistent.
 */
export function resolveCompareVerdictDisplay(input: {
  hasUploadedPdf: boolean;
  isDualReady: boolean;
  enginePhase: EnginePhase;
  taskVerdict?: PdfCompareTask['verdict'] | null;
  finalVerdict?: 'PASS' | 'FAIL' | 'REVIEW_REQUIRED' | 'INCOMPLETE' | null;
  blockerTotal: number;
  headlineDiffCount: number;
  hasLocalOcrPreview?: boolean;
}): CompareVerdictDisplay {
  const {
    hasUploadedPdf,
    isDualReady,
    enginePhase,
    taskVerdict,
    finalVerdict,
    blockerTotal,
    headlineDiffCount,
    hasLocalOcrPreview = false,
  } = input;

  if (!hasUploadedPdf) {
    return { label: '待上传', cls: 'wb-badge', toneText: 'text-ink-600' };
  }
  if (!isDualReady) {
    return { label: '单边预核对', cls: 'wb-badge wb-badge-warning', toneText: 'text-warning' };
  }
  if (enginePhase === 'running') {
    return { label: '比对中…', cls: 'wb-badge wb-badge-brand', toneText: 'text-brand-700' };
  }
  if (enginePhase === 'idle') {
    return { label: '待比对', cls: 'wb-badge', toneText: 'text-ink-600' };
  }
  if (enginePhase === 'cancelled') {
    return { label: '已停止', cls: 'wb-badge wb-badge-neutral', toneText: 'text-ink-600' };
  }
  if (enginePhase === 'failed') {
    return { label: '比对失败', cls: 'wb-badge wb-badge-danger', toneText: 'text-danger' };
  }
  // Strict ADR-03 precedence: FAIL > INCOMPLETE > REVIEW_REQUIRED > PASS (unknown/missing -> INCOMPLETE)
  if (
    finalVerdict === 'FAIL' ||
    taskVerdict === '存在异常' ||
    blockerTotal > 0 ||
    headlineDiffCount > 0
  ) {
    return { label: '不一致', cls: 'wb-badge wb-badge-danger', toneText: 'text-danger' };
  }
  if (finalVerdict === 'INCOMPLETE' || taskVerdict === '无法判定') {
    return { label: '无法判定', cls: 'wb-badge wb-badge-danger', toneText: 'text-danger' };
  }
  if (finalVerdict === 'REVIEW_REQUIRED' || taskVerdict === '需复核' || hasLocalOcrPreview) {
    return { label: '需复核', cls: 'wb-badge wb-badge-warning', toneText: 'text-warning' };
  }
  if (finalVerdict === 'PASS' || taskVerdict === '一致') {
    return { label: '一致', cls: 'wb-badge wb-badge-success', toneText: 'text-success' };
  }
  return { label: '无法判定', cls: 'wb-badge wb-badge-danger', toneText: 'text-danger' };
}

export function hasReflowOrMultiPageMatches(task: PdfCompareTask | null | undefined): boolean {
  if (!task) return false;
  if ((task.summary?.globalReflow?.windowCount ?? 0) > 0) return true;
  return (task.pageMatches || []).some(
    (m) => !m.confident || m.relation !== 'one_to_one',
  );
}

const VALID_THREE_WAY_STATUS = new Set<ThreeWayStatus>([
  'MATCH',
  'OLD_MATCH_XML_ONLY',
  'NEW_MATCH_XML_ONLY',
  'OLD_PLATFORM_DIFF',
  'NEW_PLATFORM_ERR',
  'BOTH_DIFF',
  'XML_ONLY',
]);

export function mapEngineCoreChecksToThreeWay(task: PdfCompareTask): ThreeWayFieldCheck[] {
  return (task.coreChecks || []).map((chk) => {
    const rawStatus = String(chk.status || 'MATCH') as ThreeWayStatus;
    const status: ThreeWayStatus = VALID_THREE_WAY_STATUS.has(rawStatus) ? rawStatus : 'OLD_PLATFORM_DIFF';
    const severity =
      status === 'NEW_PLATFORM_ERR' || status === 'BOTH_DIFF'
        ? 'blocker'
        : status === 'OLD_PLATFORM_DIFF'
          ? 'major'
          : 'minor';
    return {
      id: `engine-check:${chk.fieldKey}`,
      fieldKey: chk.fieldKey,
      fieldLabel: chk.fieldLabel,
      xmlXPath: `doc://${task.documentType || 'policy_contract'}/${chk.fieldKey}`,
      xmlValue: String(chk.xmlValue || ''),
      oldPdfValue: String(chk.oldPdfValue || ''),
      newPdfValue: String(chk.newPdfValue || ''),
      status,
      severity,
      page: Number(chk.newPage ?? chk.oldPage ?? 1),
      oldPage: chk.oldPage ?? null,
      newPage: chk.newPage ?? null,
      note: String(chk.note || ''),
    };
  });
}

export function recordGroupKey(
  rec: Pick<VerificationRecord, 'id' | 'documentType' | 'documentKey' | 'policyNo'>,
): string {
  const docType = (rec.documentType || 'policy_contract').trim() || 'policy_contract';
  const docKey = (rec.documentKey || rec.policyNo || rec.id || '').trim();
  return `${docType}::${docKey}`;
}

const FALLBACK_PATH_LABELS: Record<string, string> = {
  imagemask_1bit_disambiguation: '1-bit ImageMask 确定性消歧',
  imagemask_1bit_checked: '1-bit ImageMask 确定性核验',
  exact_duplicate_equivalence: '重复页等价消歧',
  strict_track_a_physical_order: '严格模式 Track A 物理页序回退',
  strict_track_a_ineligible: '严格模式物理页序回退未满足条件',
  strict_track_a_blocked_unreadable: '页面不可读，阻断物理页序回退',
  unreadable_guard: '页面解析损坏保护',
  deterministic_rivals_unresolved: '确定性多维竞争页消歧未决',
};

/**
 * Build a concrete, actionable per-page diagnostic summary for page-mapping review diffs
 * (`uncertain` / `unreadable`) instead of a generic global warning.
 */
export function formatPageMappingDiagnostic(
  diff: Pick<PdfCompareDiff, 'oldPage' | 'newPage' | 'evidence'>,
): string | null {
  const ev = diff.evidence || {};
  const kind = String(ev.kind || '').trim().toLowerCase();
  if (kind !== 'uncertain' && kind !== 'unreadable') return null;

  const parts: string[] = [];
  const cands = Array.isArray(ev.topCandidates)
    ? (ev.topCandidates as Array<Record<string, unknown>>)
        .slice(0, 3)
        .filter((c) => c && c.newPage != null)
        .map((c) => `目标 P.${c.newPage}(${Number(c.score ?? 0).toFixed(2)})`)
    : [];
  if (cands.length > 0) {
    parts.push(`候选页：${cands.join(' / ')}`);
  }
  const fb = String(ev.fallbackAttempted || '').trim();
  if (fb) {
    parts.push(`已尝试回退：${FALLBACK_PATH_LABELS[fb] || fb}`);
  }
  const reason = String(ev.reason || '').trim();
  if (reason) {
    parts.push(`触发原因：${reason}`);
  }
  return parts.length > 0 ? parts.join(' · ') : null;
}

export interface PageMappingBadgeInfo {
  tone: 'neutral' | 'warning';
  label: string;
  title: string;
}

/**
 * Summarize structured page-mapping status for the workbench metadata strip.
 * Only flags manual review when genuine unresolved ambiguity or unreadable pages remain.
 */
export function summarizePageMappingBadge(
  task: PdfCompareTask | null | undefined,
): PageMappingBadgeInfo | null {
  const pm = task?.summary?.pageMappingSummary;
  if (!pm) return null;
  const reviewPages = Number(pm.ambiguousCount || 0) + Number(pm.unreadableCount || 0);
  if (reviewPages > 0) {
    const affected = (pm.uncertainDetails || [])
      .slice(0, 5)
      .map((item) => {
        const o = (item.oldPages || []).join(',');
        const n = (item.newPages || []).join(',');
        return `基准 P.${o || '?'} ↔ 目标 P.${n || '?'}${item.reason ? `（${item.reason}）` : ''}`;
      })
      .join('；');
    return {
      tone: 'warning',
      label: `页码映射复核：${reviewPages} 页`,
      title: affected || `共 ${reviewPages} 页存在未解页面映射歧义或解析异常，请核对对应页候选明细`,
    };
  }
  const fbCount = Number(pm.fallbackConfirmedCount || 0);
  if (fbCount > 0) {
    return {
      tone: 'neutral',
      label: `页码映射：确定性回退确认 ${fbCount} 页`,
      title: `全部 ${pm.totalPairs} 对页面已确认，其中 ${fbCount} 页通过确定性回退核验确认（无额外 AI 调用）`,
    };
  }
  const structDelta =
    Number(pm.reorderedCount || 0) + Number(pm.addedCount || 0) + Number(pm.missingCount || 0);
  if (structDelta > 0) {
    const segs: string[] = [];
    if (pm.addedCount) segs.push(`增 ${pm.addedCount}`);
    if (pm.missingCount) segs.push(`删 ${pm.missingCount}`);
    if (pm.reorderedCount) segs.push(`重排 ${pm.reorderedCount}`);
    return {
      tone: 'warning',
      label: `页序结构变更：${segs.join(' · ')}`,
      title: `检测到页面结构变化（${segs.join('，')}），详见差异列表`,
    };
  }
  return null;
}

export function resolveArchiveIdentityPayload(input: {
  engineTask?: PdfCompareTask | null;
  fallbackPolicyNo?: string;
  selectedDocumentType?: DocumentTypeOption;
}): {
  documentType: string;
  documentKey: string;
  policyNo: string;
} {
  const { engineTask, fallbackPolicyNo = '', selectedDocumentType = 'auto' } = input;
  const docType =
    engineTask?.documentIdentity?.documentType ||
    engineTask?.documentType ||
    (selectedDocumentType !== 'auto' ? selectedDocumentType : 'policy_contract');
  const rawPolicyNo = (
    engineTask?.documentIdentity?.policyNo ||
    (docType === 'policy_contract' ? fallbackPolicyNo : '') ||
    ''
  ).trim();
  const docKey = (
    engineTask?.documentIdentity?.documentKey ||
    rawPolicyNo ||
    engineTask?.newFile?.name ||
    engineTask?.oldFile?.name ||
    '未命名文档'
  ).trim();
  return {
    documentType: docType,
    documentKey: docKey,
    policyNo: docType === 'policy_contract' ? rawPolicyNo || docKey : rawPolicyNo,
  };
}

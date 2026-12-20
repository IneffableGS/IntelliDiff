import { isManualVerifyPath, isPolicyVerifyPath } from '../workbenchRoutes';

export type PdfWorkspaceMode = 'generic-pdf' | 'policy-verify' | 'manual-verify';

export type PageHeatLevel = 'none' | 'low' | 'medium' | 'high';

export interface PageComparisonSummaryItem {
  pageNumber: number;
  diffCount: number;
  sectionName?: string;
}

export interface PageHeatItem extends PageComparisonSummaryItem {
  heat: PageHeatLevel;
}

export interface PageHeatOverview {
  totalPages: number;
  changedPageCount: number;
  unchangedPageCount: number;
  totalDiffs: number;
  items: PageHeatItem[];
}

export interface GenericPdfReportDiffItem {
  id: string;
  pageNumber: number;
  kindLabel: string;
  title: string;
  oldValue?: string;
  newValue?: string;
  detail?: string;
  severity?: string;
}

export interface GenericPdfHtmlReportInput {
  oldFileName: string;
  newFileName: string;
  oldPageCount: number;
  newPageCount: number;
  verdictLabel: string;
  generatedAt?: string;
  durationLabel?: string;
  pageSummary: PageHeatOverview;
  diffs: GenericPdfReportDiffItem[];
}

/**
 * Determine whether the current PDF route is the general-purpose PDF Compare tool
 * or a domain-locked Business Verification cockpit.
 */
export function resolvePdfWorkspaceMode(routePath: string): PdfWorkspaceMode {
  if (isPolicyVerifyPath(routePath)) return 'policy-verify';
  if (isManualVerifyPath(routePath)) return 'manual-verify';
  return 'generic-pdf';
}

export function isBusinessVerifyMode(mode: PdfWorkspaceMode): boolean {
  return mode === 'policy-verify' || mode === 'manual-verify';
}

export function classifyPageHeat(diffCount: number): PageHeatLevel {
  if (diffCount <= 0) return 'none';
  if (diffCount <= 2) return 'low';
  if (diffCount <= 6) return 'medium';
  return 'high';
}

export function buildPageHeatOverview(
  pages: PageComparisonSummaryItem[]
): PageHeatOverview {
  const items: PageHeatItem[] = pages.map((page) => ({
    ...page,
    heat: classifyPageHeat(page.diffCount),
  }));
  const changedPageCount = items.filter((p) => p.diffCount > 0).length;
  const totalDiffs = items.reduce((sum, p) => sum + Math.max(0, p.diffCount), 0);
  return {
    totalPages: items.length,
    changedPageCount,
    unchangedPageCount: Math.max(0, items.length - changedPageCount),
    totalDiffs,
    items,
  };
}

export function escapeReportHtml(value: string): string {
  return value
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

/**
 * Generates a self-contained, offline-printable HTML comparison report for
 * the general-purpose PDF Compare workspace (Draftable / Acrobat style).
 */
export function buildGenericPdfHtmlReport(input: GenericPdfHtmlReportInput): string {
  const generatedAt = input.generatedAt || new Date().toLocaleString('zh-CN');
  const pageDelta = input.newPageCount - input.oldPageCount;
  const deltaText =
    pageDelta === 0
      ? '页数一致'
      : pageDelta > 0
        ? `目标文档多 ${pageDelta} 页`
        : `目标文档少 ${Math.abs(pageDelta)} 页`;

  const changedPagesHtml = input.pageSummary.items
    .filter((p) => p.diffCount > 0)
    .map(
      (p) =>
        `<span class="pill pill-${p.heat}">P.${p.pageNumber}${p.sectionName ? ` · ${escapeReportHtml(p.sectionName)}` : ''}（${p.diffCount} 处）</span>`
    )
    .join('');

  const rowsHtml =
    input.diffs.length === 0
      ? `<tr><td colspan="5" class="empty">双版 PDF 未检出内容差异。</td></tr>`
      : input.diffs
          .map(
            (d, idx) => `
          <tr>
            <td class="num">${idx + 1}</td>
            <td class="num">P.${d.pageNumber}</td>
            <td><span class="tag">${escapeReportHtml(d.kindLabel)}</span></td>
            <td>
              <div class="title">${escapeReportHtml(d.title)}</div>
              ${d.detail ? `<div class="sub">${escapeReportHtml(d.detail)}</div>` : ''}
            </td>
            <td>
              <div class="val old"><span>旧：</span>${escapeReportHtml(d.oldValue || '（空）')}</div>
              <div class="val new"><span>新：</span>${escapeReportHtml(d.newValue || '（空）')}</div>
            </td>
          </tr>`
          )
          .join('');

  return `<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>PDF 内容对比报告 · ${escapeReportHtml(input.oldFileName)} vs ${escapeReportHtml(input.newFileName)}</title>
  <style>
    :root { --ink:#171717; --muted:#525252; --line:#e5e5e5; --bg:#fafafa; --card:#ffffff; --brand:#1d4ed8; --warn:#b45309; --danger:#b91c1c; --ok:#15803d; }
    * { box-sizing:border-box; }
    body { margin:0; padding:32px 24px; background:var(--bg); color:var(--ink); font:14px/1.6 -apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif; }
    .wrap { max-width:1080px; margin:0 auto; background:var(--card); border:1px solid var(--line); padding:28px 32px; }
    header { display:flex; justify-content:space-between; align-items:flex-start; gap:16px; border-bottom:1px solid var(--line); padding-bottom:18px; margin-bottom:20px; }
    h1 { margin:0 0 6px; font-size:20px; font-weight:600; }
    .meta { color:var(--muted); font-size:12.5px; }
    .verdict { padding:6px 12px; border:1px solid var(--line); font-weight:600; font-size:13px; background:#f5f5f5; white-space:nowrap; }
    .grid { display:grid; grid-template-columns:repeat(4, minmax(0, 1fr)); gap:12px; margin-bottom:20px; }
    .kpi { border:1px solid var(--line); padding:12px 14px; background:#fcfcfc; }
    .kpi .k { font-size:12px; color:var(--muted); }
    .kpi .v { font-size:20px; font-weight:600; margin-top:4px; font-variant-numeric:tabular-nums; }
    .files { display:grid; grid-template-columns:1fr 1fr; gap:12px; margin-bottom:20px; }
    .file-box { border:1px solid var(--line); padding:10px 14px; font-size:13px; }
    .pills { display:flex; flex-wrap:wrap; gap:8px; margin:8px 0 22px; }
    .pill { display:inline-block; padding:3px 9px; font-size:12px; border:1px solid var(--line); background:#f8fafc; font-variant-numeric:tabular-nums; }
    .pill-low { border-color:#fcd34d; background:#fffbeb; color:var(--warn); }
    .pill-medium { border-color:#fb923c; background:#fff7ed; color:#c2410c; }
    .pill-high { border-color:#fca5a5; background:#fef2f2; color:var(--danger); }
    table { width:100%; border-collapse:collapse; font-size:13px; }
    th, td { border:1px solid var(--line); padding:9px 10px; vertical-align:top; text-align:left; }
    th { background:#f5f5f5; font-weight:600; color:var(--muted); font-size:12px; }
    .num { font-variant-numeric:tabular-nums; white-space:nowrap; }
    .tag { display:inline-block; padding:2px 7px; background:#eff6ff; color:var(--brand); font-size:12px; white-space:nowrap; }
    .title { font-weight:600; }
    .sub { color:var(--muted); font-size:12px; margin-top:3px; }
    .val { font-size:12.5px; word-break:break-all; }
    .val.old span { color:var(--danger); font-weight:600; }
    .val.new span { color:var(--ok); font-weight:600; }
    .empty { text-align:center; padding:28px; color:var(--muted); }
    @media print { body { padding:0; background:#fff; } .wrap { border:none; padding:0; } }
  </style>
</head>
<body>
  <div class="wrap">
    <header>
      <div>
        <h1>PDF 内容对比报告</h1>
        <div class="meta">生成时间：${escapeReportHtml(generatedAt)}${input.durationLabel ? ` · 对比耗时：${escapeReportHtml(input.durationLabel)}` : ''}</div>
      </div>
      <div class="verdict">${escapeReportHtml(input.verdictLabel)}</div>
    </header>

    <div class="files">
      <div class="file-box"><strong>基准文档（旧）：</strong>${escapeReportHtml(input.oldFileName)}（${input.oldPageCount} 页）</div>
      <div class="file-box"><strong>目标文档（新）：</strong>${escapeReportHtml(input.newFileName)}（${input.newPageCount} 页 · ${escapeReportHtml(deltaText)}）</div>
    </div>

    <div class="grid">
      <div class="kpi"><div class="k">检出差异总数</div><div class="v">${input.diffs.length}</div></div>
      <div class="kpi"><div class="k">有差异页数</div><div class="v">${input.pageSummary.changedPageCount} / ${input.pageSummary.totalPages}</div></div>
      <div class="kpi"><div class="k">无差异页数</div><div class="v">${input.pageSummary.unchangedPageCount}</div></div>
      <div class="kpi"><div class="k">页数变化</div><div class="v">${pageDelta > 0 ? `+${pageDelta}` : pageDelta}</div></div>
    </div>

    ${
      changedPagesHtml
        ? `<div class="meta">有差异页分布</div><div class="pills">${changedPagesHtml}</div>`
        : ''
    }

    <table>
      <thead>
        <tr>
          <th style="width:48px">#</th>
          <th style="width:68px">页码</th>
          <th style="width:96px">类型</th>
          <th style="width:34%">变更位置与说明</th>
          <th>基准 vs 目标内容</th>
        </tr>
      </thead>
      <tbody>
        ${rowsHtml}
      </tbody>
    </table>
  </div>
</body>
</html>`;
}

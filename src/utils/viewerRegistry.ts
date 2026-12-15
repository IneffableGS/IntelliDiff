/**
 * Frontend Multi-Format Viewer Registry (Phase 2-3 / ADR-0002).
 *
 * Registers all 6 active production-implemented format viewers:
 * - `pdf` (`RealPdfDualViewer`)
 * - `image` (`ImageDiffViewer`)
 * - `text` (`TextDiffViewer`)
 * - `markdown` (`MarkdownDiffViewer`)
 * - `structured_data` (`StructuredDataViewer`: JSON / XML / YAML / CSV)
 * - `code` (`CodeDiffViewer`)
 */

import type { FormatFamily } from '../types/unifiedCompare';

export interface ViewerRegistration {
  viewerId: string;
  formatFamily: FormatFamily;
  displayName: string;
  engineId: string;
  supportedModes: string[];
  supportsSyncScroll: boolean;
  supportsSyncZoom: boolean;
  supportsFocusMode: boolean;
  active: boolean;
}

class CompareViewerRegistry {
  private readonly viewers = new Map<FormatFamily, ViewerRegistration>();

  register(entry: ViewerRegistration): void {
    this.viewers.set(entry.formatFamily, entry);
  }

  get(formatFamily: FormatFamily): ViewerRegistration | undefined {
    return this.viewers.get(formatFamily);
  }

  hasActiveViewer(formatFamily: FormatFamily): boolean {
    return Boolean(this.viewers.get(formatFamily)?.active);
  }

  listActive(): ViewerRegistration[] {
    return Array.from(this.viewers.values()).filter((v) => v.active);
  }
}

export const viewerRegistry = new CompareViewerRegistry();

viewerRegistry.register({
  viewerId: 'pdf_dual_viewer',
  formatFamily: 'pdf',
  displayName: '双屏 PDF 语义对比工作台',
  engineId: 'pdf_v31',
  supportedModes: ['side-by-side', 'reflow', 'heatmap'],
  supportsSyncScroll: true,
  supportsSyncZoom: true,
  supportsFocusMode: true,
  active: true,
});

viewerRegistry.register({
  viewerId: 'image_diff_viewer',
  formatFamily: 'image',
  displayName: '图像视觉对比查看器 (并排 / 叠加 / 卷帘 / 热力图)',
  engineId: 'image_v1',
  supportedModes: ['side-by-side', 'overlay', 'curtain', 'heatmap'],
  supportsSyncScroll: false,
  supportsSyncZoom: true,
  supportsFocusMode: true,
  active: true,
});

viewerRegistry.register({
  viewerId: 'text_diff_viewer',
  formatFamily: 'text',
  displayName: '纯文本行内字符级对比查看器 (TXT / LOG)',
  engineId: 'text_v1',
  supportedModes: ['side-by-side', 'unified'],
  supportsSyncScroll: true,
  supportsSyncZoom: false,
  supportsFocusMode: true,
  active: true,
});

viewerRegistry.register({
  viewerId: 'markdown_diff_viewer',
  formatFamily: 'markdown',
  displayName: 'Markdown 源码 / AST 结构 / 安全渲染对比查看器',
  engineId: 'markdown_v1',
  supportedModes: ['source', 'structural', 'rendered'],
  supportsSyncScroll: true,
  supportsSyncZoom: false,
  supportsFocusMode: true,
  active: true,
});

viewerRegistry.register({
  viewerId: 'structured_data_viewer',
  formatFamily: 'structured_data',
  displayName: '结构化数据专业查看器 (JSON / XML / YAML / CSV)',
  engineId: 'structured_v1',
  supportedModes: ['structured', 'raw'],
  supportsSyncScroll: true,
  supportsSyncZoom: false,
  supportsFocusMode: true,
  active: true,
});

viewerRegistry.register({
  viewerId: 'code_diff_viewer',
  formatFamily: 'code',
  displayName: '多语言代码 AST 与语法高亮对比查看器',
  engineId: 'code_v1',
  supportedModes: ['side-by-side', 'unified', 'ast-outline'],
  supportsSyncScroll: true,
  supportsSyncZoom: false,
  supportsFocusMode: true,
  active: true,
});

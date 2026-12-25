import React, { useState } from 'react';
import { AlertCircle, ChevronDown } from 'lucide-react';
import type { DocumentAIOverlay } from '../types/documentAi';

export interface DocumentAiEvidenceDrawerProps {
  overlay: DocumentAIOverlay | null | undefined;
}

/**
 * Read-only collapsible Document AI evidence drawer for the PDF Compare workbench.
 * Strictly displays advisory OCR / VL layout results without modifying authoritative verdicts.
 */
export const DocumentAiEvidenceDrawer: React.FC<DocumentAiEvidenceDrawerProps> = ({ overlay }) => {
  const [open, setOpen] = useState(false);

  if (!overlay || !overlay.applied || overlay.results.length === 0) {
    return null;
  }

  const degradedCount = overlay.degradedCount ?? overlay.results.filter((r) => r.degraded).length;
  const okCount = overlay.okCount ?? overlay.results.filter((r) => r.ok).length;

  return (
    <div className="space-y-2">
      <button
        type="button"
        className="wb-badge wb-badge-brand cursor-pointer inline-flex items-center gap-1.5"
        aria-expanded={open}
        onClick={() => setOpen((prev) => !prev)}
      >
        <span>
          文档 AI 辅助证据（{overlay.mode.toUpperCase()} · 成功 {okCount} / 降级 {degradedCount}）
        </span>
        <ChevronDown className={`w-3 h-3 transition-transform ${open ? 'rotate-180' : ''}`} />
      </button>

      {open && (
        <div className="wb-glass-well p-4 space-y-3 text-[13px]">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border-subtle pb-2">
            <span className="font-medium text-ink-900">
              外部文档解析辅助证据（只读，最终裁决以确定性对比引擎为准）
            </span>
            <span className="wb-mono text-[12px] text-ink-500">
              authoritative: {overlay.authoritativeSource}
            </span>
          </div>

          {degradedCount > 0 && (
            <div className="border border-danger-border bg-danger-soft px-3 py-2 text-[12.5px] text-danger flex items-center gap-2">
              <AlertCircle className="w-4 h-4 shrink-0" />
              <span>
                有 {degradedCount} 次外部文档解析发生超时、熔断或降级，系统已自动回退至确定性对比引擎，绝不将降级页判定为一致。
              </span>
            </div>
          )}

          {(overlay.advisoryNotes || []).map((note, idx) => (
            <p key={idx} className="m-0 wb-meta text-[12.5px] text-ink-600">
              {note}
            </p>
          ))}

          <div className="space-y-2.5">
            {overlay.results.map((item) => (
              <div key={item.requestId} className="border border-border-subtle bg-surface-0/75 p-3 space-y-2">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="wb-mono text-[12px] text-ink-700">{item.requestId}</span>
                    <span className={`wb-badge ${item.ok ? 'wb-badge-success' : 'wb-badge-danger'}`}>
                      {item.status}
                    </span>
                    <span className="wb-badge">{item.profile}</span>
                    {item.cacheHit && <span className="wb-badge wb-badge-brand">缓存命中</span>}
                  </div>
                  <span className="wb-num text-[12px] text-ink-500">
                    {Math.round(item.elapsedMs)} ms · {item.receivedPages}/{item.expectedPages} 页
                  </span>
                </div>

                {item.errorMessage && (
                  <p className="m-0 text-[12.5px] text-danger break-all">{item.errorMessage}</p>
                )}

                {item.pages.map((pg) => (
                  <div key={pg.pageNo} className="border-t border-border-subtle/70 pt-2 space-y-1.5">
                    <div className="flex items-center justify-between text-[12px] text-ink-600">
                      <span>第 {pg.pageNo} 页 · 文本块 {pg.textBlocks.length} · 表格 {pg.tables.length}</span>
                      {pg.avgConfidence != null && (
                        <span className="wb-num">均值置信度 {(pg.avgConfidence * 100).toFixed(1)}%</span>
                      )}
                    </div>
                    {pg.rawText && (
                      <pre className="wb-mono m-0 max-h-40 overflow-auto whitespace-pre-wrap break-all border border-border-subtle bg-surface-2 p-2.5 text-[12px] text-ink-900">
                        {pg.rawText.slice(0, 1200)}
                      </pre>
                    )}
                    {pg.tables.length > 0 && (
                      <div className="text-[12px] text-ink-700">
                        检测到 {pg.tables.length} 个结构化表格（已保留纯文本/Markdown 证据，未执行非安全 HTML 注入）。
                      </div>
                    )}
                  </div>
                ))}
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
};

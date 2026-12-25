import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  AlertTriangle,
  ChevronDown,
  ChevronRight,
  Loader2,
  Play,
  ShieldCheck,
  Square,
} from 'lucide-react';
import { apiJson } from '../utils/api';
import type { DocumentAIOverlayPayload } from '../types/documentAi';

export interface DocumentAiEvidenceDrawerProps {
  taskId?: string;
  currentPage?: number;
  initialOverlay?: DocumentAIOverlayPayload | null;
  canTrigger?: boolean;
  onOverlayUpdated?: (overlay: DocumentAIOverlayPayload | null) => void;
}

export const DocumentAiEvidenceDrawer: React.FC<DocumentAiEvidenceDrawerProps> = ({
  taskId,
  currentPage,
  initialOverlay = null,
  canTrigger = false,
  onOverlayUpdated,
}) => {
  const [expanded, setExpanded] = useState(false);
  const [overlay, setOverlay] = useState<DocumentAIOverlayPayload | null>(initialOverlay);
  const [side, setSide] = useState<'both' | 'old' | 'new'>('both');
  const [submitting, setSubmitting] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const [actionMsg, setActionMsg] = useState<string | null>(null);
  const [actionErr, setActionErr] = useState<string | null>(null);
  const activeTaskIdRef = useRef<string | undefined>(taskId);

  useEffect(() => {
    activeTaskIdRef.current = taskId;
  }, [taskId]);

  useEffect(() => {
    setOverlay(initialOverlay ?? null);
  }, [initialOverlay]);

  const fetchTaskOverlay = useCallback(async () => {
    if (!taskId) return;
    const requestedTaskId = taskId;
    try {
      const { response, data } = await apiJson<{
        data?: { documentAi?: DocumentAIOverlayPayload | null };
      }>(`/api/v1/document-ai/tasks/${encodeURIComponent(requestedTaskId)}`);
      if (activeTaskIdRef.current !== requestedTaskId) return;
      if (response.ok && data?.data) {
        const next = data.data.documentAi ?? null;
        setOverlay(next);
        onOverlayUpdated?.(next);
      }
    } catch {
      // keep existing persisted view
    }
  }, [onOverlayUpdated, taskId]);

  // Recover persisted Document AI evidence on task switch or page reload
  useEffect(() => {
    setActionMsg(null);
    setActionErr(null);
    if (!taskId) {
      setOverlay(null);
      return;
    }
    void fetchTaskOverlay();
  }, [fetchTaskOverlay, taskId]);

  const jobStatus = overlay?.job?.status;
  const isJobActive = jobStatus === 'QUEUED' || jobStatus === 'RUNNING';

  useEffect(() => {
    if (!taskId || !isJobActive) return;
    const timer = window.setInterval(() => {
      void fetchTaskOverlay();
    }, 3000);
    return () => window.clearInterval(timer);
  }, [fetchTaskOverlay, isJobActive, taskId]);

  const triggerRun = useCallback(
    async (pages?: number[]) => {
      if (!taskId) return;
      setSubmitting(true);
      setActionErr(null);
      setActionMsg(null);
      try {
        const { response, data } = await apiJson<{
          data?: {
            accepted?: boolean;
            status?: string;
            message?: string;
            documentAi?: DocumentAIOverlayPayload;
          };
          error?: { message?: string };
        }>(`/api/v1/document-ai/tasks/${encodeURIComponent(taskId)}/run`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            pages: pages && pages.length > 0 ? pages : undefined,
            side,
            async: true,
          }),
        });
        if (response.ok && data?.data) {
          if (data.data.documentAi) {
            setOverlay(data.data.documentAi);
            onOverlayUpdated?.(data.data.documentAi);
          }
          setExpanded(true);
          setActionMsg(
            data.data.accepted
              ? `已提交辅助解析任务（状态：${data.data.status || 'QUEUED'}），完成后自动更新证据。`
              : data.data.message || `未触发（${data.data.status || 'skipped'}）`
          );
        } else {
          setActionErr(data?.error?.message || `触发辅助解析失败 (HTTP ${response.status})`);
        }
      } catch (err) {
        setActionErr(err instanceof Error ? err.message : '触发辅助解析请求异常');
      } finally {
        setSubmitting(false);
      }
    },
    [onOverlayUpdated, side, taskId]
  );

  const handleCancel = useCallback(async () => {
    if (!taskId) return;
    setCancelling(true);
    setActionErr(null);
    try {
      const { response, data } = await apiJson<{
        data?: { cancelled?: boolean; status?: string };
        error?: { message?: string };
      }>(`/api/v1/document-ai/tasks/${encodeURIComponent(taskId)}/cancel`, {
        method: 'POST',
      });
      if (response.ok) {
        setActionMsg(`取消指令已受理（${data?.data?.status || 'CANCELLED'}）`);
        await fetchTaskOverlay();
      } else {
        setActionErr(data?.error?.message || `取消失败 (HTTP ${response.status})`);
      }
    } catch (err) {
      setActionErr(err instanceof Error ? err.message : '取消任务异常');
    } finally {
      setCancelling(false);
    }
  }, [fetchTaskOverlay, taskId]);

  const results = overlay?.results || [];
  const okCount = overlay?.okCount ?? results.filter((r) => r.ok).length;
  const degradedCount = overlay?.degradedCount ?? results.filter((r) => r.degraded).length;

  return (
    <section className="glass-panel rounded-none border border-border-subtle" aria-label="Document AI 辅助复核证据">
      <div className="px-4 py-3 flex flex-wrap items-center justify-between gap-2.5 border-b border-border-subtle">
        <button
          type="button"
          onClick={() => setExpanded((v) => !v)}
          className="flex items-center gap-2 text-left text-[13.5px] font-semibold text-ink-900"
        >
          {expanded ? <ChevronDown className="w-4 h-4 text-brand-600" /> : <ChevronRight className="w-4 h-4 text-ink-400" />}
          <span>Document AI 辅助复核证据（只读旁路）</span>
          {overlay?.mode && <span className="wb-badge wb-badge-brand wb-mono">{overlay.mode.toUpperCase()}</span>}
          {jobStatus && (
            <span
              className={`wb-badge wb-mono ${
                jobStatus === 'COMPLETED'
                  ? 'wb-badge-success'
                  : isJobActive
                    ? 'wb-badge-brand'
                    : 'wb-badge-warning'
              }`}
            >
              {jobStatus}
            </span>
          )}
          <span className="wb-meta wb-num text-[12px]">
            成功 {okCount} · 降级 {degradedCount}
          </span>
        </button>

        {canTrigger && taskId && (
          <div className="flex flex-wrap items-center gap-2">
            <select
              aria-label="选择文档侧"
              value={side}
              onChange={(e) => setSide(e.target.value as 'both' | 'old' | 'new')}
              className="wb-input h-8 px-2 text-[12px] bg-white"
            >
              <option value="both">双侧（基准+目标）</option>
              <option value="old">仅基准文档 (old)</option>
              <option value="new">仅目标文档 (new)</option>
            </select>
            {typeof currentPage === 'number' && currentPage > 0 && (
              <button
                type="button"
                disabled={submitting || isJobActive}
                onClick={() => void triggerRun([currentPage])}
                className="wb-btn-secondary h-8 px-2.5 text-[12px] inline-flex items-center gap-1"
              >
                {submitting ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Play className="w-3.5 h-3.5" />}
                <span>复核第 {currentPage} 页</span>
              </button>
            )}
            <button
              type="button"
              disabled={submitting || isJobActive}
              onClick={() => void triggerRun(undefined)}
              className="wb-btn-primary h-8 px-2.5 text-[12px] inline-flex items-center gap-1"
            >
              {submitting ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Play className="w-3.5 h-3.5" />}
              <span>智能筛选困难页复核</span>
            </button>
            {isJobActive && (
              <button
                type="button"
                disabled={cancelling}
                onClick={() => void handleCancel()}
                className="wb-btn-secondary h-8 px-2.5 text-[12px] inline-flex items-center gap-1 text-danger"
              >
                <Square className="w-3 h-3" />
                <span>取消</span>
              </button>
            )}
          </div>
        )}
      </div>

      {expanded && (
        <div className="p-4 space-y-3">
          <div className="flex items-center gap-2 text-[12px] text-ink-600 bg-surface-1 border border-border-subtle rounded-none px-3 py-2">
            <ShieldCheck className="w-4 h-4 text-brand-600 shrink-0" />
            <span>
              权威来源：确定性 PDF 对比引擎。以下识别结果仅用于困难页/表格人工复核，不修改主裁决、核心字段矩阵或确定性差异列表。
            </span>
          </div>

          {actionErr && (
            <div role="alert" className="rounded-none border border-danger-line bg-danger-soft px-3 py-2 text-[12.5px] text-danger">
              {actionErr}
            </div>
          )}
          {actionMsg && (
            <div className="rounded-none border border-brand-200 bg-brand-50/60 px-3 py-2 text-[12.5px] text-brand-800">
              {actionMsg}
            </div>
          )}

          {overlay?.advisoryNotes && overlay.advisoryNotes.length > 0 && (
            <div className="space-y-1">
              {overlay.advisoryNotes.map((note, idx) => (
                <div
                  key={idx}
                  className="flex items-start gap-2 rounded-none border border-warning-line bg-warning-soft px-3 py-2 text-[12.5px] text-warning"
                >
                  <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5" />
                  <span>{note}</span>
                </div>
              ))}
            </div>
          )}

          {results.length === 0 ? (
            <div className="wb-glass-well p-4 text-center text-[12.5px] text-ink-600">
              {isJobActive
                ? '辅助解析任务正在排队/执行中，请稍候…'
                : '当前任务尚未生成 Document AI 辅助证据。可使用上方按钮按需发起单页或困难页复核。'}
            </div>
          ) : (
            <div className="space-y-2.5">
              {results.map((item) => (
                <div
                  key={item.requestId}
                  className="bg-white/90 border border-border-subtle rounded-none p-3 space-y-2"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2 text-[12.5px]">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="wb-badge wb-mono">
                        {item.side === 'old' ? '基准文档 (old)' : item.side === 'new' ? '目标文档 (new)' : '页面'}
                        {item.pageNo ? ` · P${item.pageNo}` : ''}
                      </span>
                      <span className={`wb-badge ${item.ok ? 'wb-badge-success' : 'wb-badge-warning'}`}>
                        {item.status}
                      </span>
                      <span className="wb-mono text-ink-500">{item.profile}</span>
                    </div>
                    <div className="wb-mono text-[12px] text-ink-500">
                      {Math.round(item.elapsedMs)} ms{item.cacheHit ? ' · CACHE' : ''} · {item.requestId}
                    </div>
                  </div>

                  {item.errorMessage && (
                    <div className="text-[12.5px] text-danger break-words">{item.errorMessage}</div>
                  )}

                  {item.pages.map((pg, idx) => (
                    <div key={`${item.requestId}-p-${idx}`} className="space-y-1.5 border-t border-border-subtle pt-2">
                      <div className="wb-meta text-[12px]">
                        第 {pg.pageNo} 页 · 文本块 {pg.textBlocks.length} · 表格 {pg.tables.length}
                        {pg.avgConfidence != null ? ` · 平均置信度 ${(pg.avgConfidence * 100).toFixed(1)}%` : ''}
                      </div>
                      {pg.rawText && (
                        <pre className="bg-surface-1 border border-border-subtle rounded-none p-2.5 text-[12px] wb-mono text-ink-800 whitespace-pre-wrap max-h-48 overflow-auto">
                          {pg.rawText}
                        </pre>
                      )}
                      {pg.tables.length > 0 && (
                        <div className="space-y-1">
                          {pg.tables.map((tbl, tIdx) => (
                            <pre
                              key={tIdx}
                              className="bg-brand-50/30 border border-brand-200/60 rounded-none p-2 text-[12px] wb-mono text-ink-800 whitespace-pre-wrap max-h-40 overflow-auto"
                            >
                              {tbl.markdown || tbl.html || '[结构化表格已提取]'}
                            </pre>
                          ))}
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </section>
  );
};

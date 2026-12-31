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
import type {
  DocumentAIOverlayPayload,
  DocumentProfileSummary,
} from '../types/documentAi';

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
  const [taskProfile, setTaskProfile] = useState<DocumentProfileSummary | null>(null);
  const [profileCacheHit, setProfileCacheHit] = useState(false);
  const [loadingProfile, setLoadingProfile] = useState(false);
  const [savingProfile, setSavingProfile] = useState(false);
  const [showProfilePanel, setShowProfilePanel] = useState(false);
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
    setTaskProfile(null);
    setShowProfilePanel(false);
    if (!taskId) {
      setOverlay(null);
      return;
    }
    void fetchTaskOverlay();
  }, [fetchTaskOverlay, taskId]);

  const loadTaskProfile = useCallback(async () => {
    if (!taskId) return;
    const requestedTaskId = taskId;
    setLoadingProfile(true);
    setActionErr(null);
    try {
      const targetSide = side === 'new' ? 'new' : 'old';
      const { response, data } = await apiJson<{
        data?: { available?: boolean; cacheHit?: boolean; profile?: DocumentProfileSummary | null };
        error?: { message?: string };
      }>(`/api/v1/document-ai/tasks/${encodeURIComponent(requestedTaskId)}/profile?side=${targetSide}`);
      if (activeTaskIdRef.current !== requestedTaskId) return;
      if (response.ok && data?.data) {
        setTaskProfile(data.data.profile ?? null);
        setProfileCacheHit(Boolean(data.data.cacheHit));
        setShowProfilePanel(true);
        setExpanded(true);
      } else {
        setActionErr(data?.error?.message || `加载文档画像失败 (HTTP ${response.status})`);
      }
    } catch (err) {
      if (activeTaskIdRef.current !== requestedTaskId) return;
      setActionErr(err instanceof Error ? err.message : '加载文档画像异常');
    } finally {
      if (activeTaskIdRef.current === requestedTaskId) {
        setLoadingProfile(false);
      }
    }
  }, [side, taskId]);

  const saveAsReferenceProfile = useCallback(async () => {
    if (!taskId) return;
    const requestedTaskId = taskId;
    setSavingProfile(true);
    setActionErr(null);
    setActionMsg(null);
    try {
      const targetSide = side === 'new' ? 'new' : 'old';
      const { response, data } = await apiJson<{
        data?: { profile?: DocumentProfileSummary };
        error?: { message?: string };
      }>(`/api/v1/document-ai/profiles/from-task/${encodeURIComponent(requestedTaskId)}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ side: targetSide, baselineRole: 'template_profile_reference' }),
      });
      if (activeTaskIdRef.current !== requestedTaskId) return;
      if (response.ok && data?.data?.profile) {
        setTaskProfile(data.data.profile);
        setShowProfilePanel(true);
        setActionMsg(`已保存脱敏基准文档画像 ${data.data.profile.templateId}（仅结构与路由先验，不含客户动态业务值）。`);
      } else {
        setActionErr(data?.error?.message || `保存文档画像失败 (HTTP ${response.status})`);
      }
    } catch (err) {
      if (activeTaskIdRef.current !== requestedTaskId) return;
      setActionErr(err instanceof Error ? err.message : '保存文档画像异常');
    } finally {
      if (activeTaskIdRef.current === requestedTaskId) {
        setSavingProfile(false);
      }
    }
  }, [side, taskId]);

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
    async (pages?: number[], resume = true) => {
      if (!taskId) return;
      const requestedTaskId = taskId;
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
        }>(`/api/v1/document-ai/tasks/${encodeURIComponent(requestedTaskId)}/run`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            pages: pages && pages.length > 0 ? pages : undefined,
            side,
            strategy: 'auto',
            resume,
            async: true,
          }),
        });
        if (activeTaskIdRef.current !== requestedTaskId) return;
        if (response.ok && data?.data) {
          if (data.data.documentAi) {
            setOverlay(data.data.documentAi);
            onOverlayUpdated?.(data.data.documentAi);
          }
          setExpanded(true);
          setActionMsg(
            data.data.accepted
              ? `已提交辅助解析任务（状态：${data.data.status || 'QUEUED'}），区域完成后将渐进式落盘更新。`
              : data.data.message || `未触发（${data.data.status || 'skipped'}）`
          );
        } else {
          setActionErr(data?.error?.message || `触发辅助解析失败 (HTTP ${response.status})`);
        }
      } catch (err) {
        if (activeTaskIdRef.current !== requestedTaskId) return;
        setActionErr(err instanceof Error ? err.message : '触发辅助解析请求异常');
      } finally {
        if (activeTaskIdRef.current === requestedTaskId) {
          setSubmitting(false);
        }
      }
    },
    [onOverlayUpdated, side, taskId]
  );

  const handleCancel = useCallback(async () => {
    if (!taskId) return;
    const requestedTaskId = taskId;
    setCancelling(true);
    setActionErr(null);
    try {
      const { response, data } = await apiJson<{
        data?: { cancelled?: boolean; status?: string };
        error?: { message?: string };
      }>(`/api/v1/document-ai/tasks/${encodeURIComponent(requestedTaskId)}/cancel`, {
        method: 'POST',
      });
      if (activeTaskIdRef.current !== requestedTaskId) return;
      if (response.ok) {
        setActionMsg(`取消指令已受理（${data?.data?.status || 'CANCELLED'}）`);
        await fetchTaskOverlay();
      } else {
        setActionErr(data?.error?.message || `取消失败 (HTTP ${response.status})`);
      }
    } catch (err) {
      if (activeTaskIdRef.current !== requestedTaskId) return;
      setActionErr(err instanceof Error ? err.message : '取消任务异常');
    } finally {
      if (activeTaskIdRef.current === requestedTaskId) {
        setCancelling(false);
      }
    }
  }, [fetchTaskOverlay, taskId]);

  const results = overlay?.results || [];
  const okCount = overlay?.okCount ?? results.filter((r) => r.ok).length;
  const degradedCount = overlay?.degradedCount ?? results.filter((r) => r.degraded).length;
  const totalUnits = overlay?.job?.totalUnits ?? results.length;
  const completedUnits = overlay?.job?.completedUnits ?? okCount + degradedCount;
  const canResume = !isJobActive && (jobStatus === 'INTERRUPTED' || jobStatus === 'PARTIAL');
  const costAttr = overlay?.telemetry?.costAttribution;
  const timingSep = overlay?.telemetry?.timingSeparation;
  const fusion = overlay?.evidenceFusion;
  const currentProfilePage =
    taskProfile?.pages?.find((p) => p.pageNo === (currentPage || 1)) || taskProfile?.pages?.[0] || null;

  const formatAiAuxLabel = (status?: string) => {
    if (status === 'AVAILABLE_AGREED') return '可用 · 无冲突';
    if (status === 'AVAILABLE_CONFLICTED') return '可用 · 存在冲突';
    if (status === 'PARTIAL_DEGRADED') return '部分降级';
    if (status === 'UNAVAILABLE_TIMEOUT') return '不可用 / 超时';
    return '无需调用';
  };

  const formatScopeBadge = (scope?: string) => {
    if (!scope || scope === 'full_page') return '整页';
    if (scope === 'table_region') return '表格 ROI';
    if (scope === 'expanded_context') return '字段上下文 ROI';
    if (scope === 'single_line') return '单行 ROI';
    return '局部 ROI';
  };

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
            {totalUnits > 0 ? `区域 ${completedUnits}/${totalUnits} · ` : ''}
            成功 {okCount} · 降级 {degradedCount}
            {costAttr && costAttr.cacheHits > 0 ? ` · 缓存命中 ${costAttr.cacheHits}` : ''}
            {costAttr && costAttr.singleFlightCoalesced > 0 ? ` · 在途合并 ${costAttr.singleFlightCoalesced}` : ''}
          </span>
        </button>

        {taskId && (
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              disabled={loadingProfile}
              onClick={() => void loadTaskProfile()}
              className="wb-btn-secondary h-8 px-2.5 text-[12px] inline-flex items-center gap-1"
              title="纯确定性本地画像，零外部模型调用，不含敏感业务正文"
            >
              {loadingProfile && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
              <span>{showProfilePanel ? '刷新文档画像' : '文档画像与路由'}</span>
            </button>
            {canTrigger && (
              <>
                <button
                  type="button"
                  disabled={savingProfile}
                  onClick={() => void saveAsReferenceProfile()}
                  className="wb-btn-secondary h-8 px-2.5 text-[12px] inline-flex items-center gap-1"
                >
                  {savingProfile && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
                  <span>保存基准画像</span>
                </button>
                <select
                  aria-label="选择文档侧"
                  value={side}
                  onChange={(e) => setSide(e.target.value as 'both' | 'old' | 'new')}
                  className="wb-input h-8 px-2 text-[12px] bg-white"
                >
                  <option value="both">智能单/双侧</option>
                  <option value="old">仅基准文档 (old)</option>
                  <option value="new">仅目标文档 (new)</option>
                </select>
                {typeof currentPage === 'number' && currentPage > 0 && (
                  <button
                    type="button"
                    disabled={submitting || isJobActive}
                    onClick={() => void triggerRun([currentPage], true)}
                    className="wb-btn-secondary h-8 px-2.5 text-[12px] inline-flex items-center gap-1"
                  >
                    {submitting ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Play className="w-3.5 h-3.5" />}
                    <span>复核第 {currentPage} 页</span>
                  </button>
                )}
                {canResume && (
                  <button
                    type="button"
                    disabled={submitting}
                    onClick={() => void triggerRun(undefined, true)}
                    className="wb-btn-secondary h-8 px-2.5 text-[12px] inline-flex items-center gap-1"
                    title="跳过已完成区域，仅续跑未完成区域"
                  >
                    <Play className="w-3.5 h-3.5" />
                    <span>断点续跑</span>
                  </button>
                )}
                <button
                  type="button"
                  disabled={submitting || isJobActive}
                  onClick={() => void triggerRun(undefined, true)}
                  className="wb-btn-primary h-8 px-2.5 text-[12px] inline-flex items-center gap-1"
                >
                  {submitting ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Play className="w-3.5 h-3.5" />}
                  <span>智能筛选困难区域复核</span>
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
              </>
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

          {fusion && (
            <div className="space-y-2">
              <div className="wb-hairline-grid grid grid-cols-1 sm:grid-cols-3 text-[12px]">
                <div className="wb-hairline-cell px-3 py-2">
                  <div className="wb-meta">差异核验状态</div>
                  <div className={`font-semibold ${fusion.hasActualDifference ? 'text-danger' : 'text-success'}`}>
                    {fusion.hasActualDifference
                      ? `发现实际差异（L1:${fusion.l1DiffCount} · 视觉:${fusion.visualDiffCount}）`
                      : '未发现业务差异'}
                  </div>
                </div>
                <div className="wb-hairline-cell px-3 py-2">
                  <div className="wb-meta">必要范围覆盖状态</div>
                  <div className={`font-semibold ${fusion.verificationCoverageComplete ? 'text-success' : 'text-warning'}`}>
                    {fusion.verificationCoverageComplete
                      ? '全部必要区域覆盖完整'
                      : `存在 ${fusion.unverifiedRegionCount} 处未完成核验/降级区域`}
                  </div>
                </div>
                <div className="wb-hairline-cell px-3 py-2">
                  <div className="wb-meta">AI 辅助证据可用性</div>
                  <div className="font-semibold text-ink-900">
                    {formatAiAuxLabel(fusion.aiAuxiliaryEvidenceStatus)}
                    {fusion.conflictCount > 0 ? `（冲突 ${fusion.conflictCount} 项）` : ''}
                  </div>
                </div>
              </div>
              {fusion.conflicts.length > 0 && (
                <div className="space-y-1">
                  {fusion.conflicts.map((cf, cIdx) => (
                    <div
                      key={cIdx}
                      className="rounded-none border border-danger-line bg-danger-soft px-3 py-1.5 text-[12px] text-danger"
                    >
                      <span className="wb-mono font-semibold mr-2">[{cf.conflictType}]</span>
                      {cf.pageNo ? `P${cf.pageNo}：` : ''}
                      {cf.rationale}
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          {showProfilePanel && taskProfile && (
            <div className="wb-glass-well border border-border-subtle p-3 space-y-2.5 text-[12px]">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-semibold text-ink-900">基准文档画像与 L1/L2/L3 路由分布</span>
                  <span className="wb-badge wb-mono">{taskProfile.templateId}</span>
                  <span className="wb-badge">文本健康度 {(taskProfile.documentTextHealthScore * 100).toFixed(0)}%</span>
                  {profileCacheHit && <span className="wb-badge wb-badge-success">C0 缓存命中</span>}
                </div>
                <span className="wb-meta wb-mono">
                  L1:{(taskProfile.routeDistribution.L1_NATIVE || 0) + (taskProfile.routeDistribution.L1_VISUAL || 0)} · L2:{taskProfile.routeDistribution.L2_OCR || 0} · L3:{taskProfile.routeDistribution.L3_VL_CANDIDATE || 0} · 复核:{taskProfile.routeDistribution.MANUAL_REVIEW || 0}
                </span>
              </div>
              {currentProfilePage && (
                <div className="space-y-1.5">
                  <div className="wb-meta">
                    当前页 P{currentProfilePage.pageNo}（{currentProfilePage.pageCategory} · 推荐 {currentProfilePage.recommendedPageRoute} · 文本 {currentProfilePage.textLayerHealth.charCount} 字 · 表格 {currentProfilePage.tableSummary.tableCount} · 红章 {currentProfilePage.visualSignals.redSealCount} · 矢量遮挡 {currentProfilePage.visualSignals.occludedTextCount ?? 0}）
                  </div>
                  {currentProfilePage.regions.length > 0 && (
                    <div className="overflow-x-auto border border-border-subtle bg-white">
                      <table className="w-full text-left border-collapse text-[12px]">
                        <thead>
                          <tr className="bg-surface-2 border-b border-border-subtle text-ink-600">
                            <th className="px-2 py-1.5 font-medium">区域 ID</th>
                            <th className="px-2 py-1.5 font-medium">类型</th>
                            <th className="px-2 py-1.5 font-medium">坐标框 (pt)</th>
                            <th className="px-2 py-1.5 font-medium">风险</th>
                            <th className="px-2 py-1.5 font-medium">推荐路径</th>
                            <th className="px-2 py-1.5 font-medium">回退</th>
                          </tr>
                        </thead>
                        <tbody>
                          {currentProfilePage.regions.slice(0, 12).map((reg) => (
                            <tr key={reg.regionId} className="border-b border-border-subtle last:border-b-0">
                              <td className="px-2 py-1 wb-mono">{reg.regionId}</td>
                              <td className="px-2 py-1">{reg.regionType}</td>
                              <td className="px-2 py-1 wb-mono">[{reg.bboxPdf.join(', ')}]</td>
                              <td className="px-2 py-1">{reg.businessRiskLevel}</td>
                              <td className="px-2 py-1"><span className="wb-badge wb-mono">{reg.recommendedRoute}</span></td>
                              <td className="px-2 py-1 wb-mono text-ink-500">{reg.fallbackRoute}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </div>
              )}
            </div>
          )}

          {(overlay?.visualPrescreenSummary || overlay?.templateMatchSummary) && (
            <div className="flex flex-wrap items-center gap-3 text-[12px] text-ink-600 bg-surface-1 border border-border-subtle px-3 py-1.5 wb-mono">
              {overlay.visualPrescreenSummary && (
                <span>
                  L1-B 视觉预筛：{overlay.visualPrescreenSummary.pagesScreened} 页 · 精确短接 {overlay.visualPrescreenSummary.exactMatchShortCircuits} 页 · 1-bit ImageMask {overlay.visualPrescreenSummary.imagemaskFastPages} 页 · 差异候选 {overlay.visualPrescreenSummary.diffPagesDetected} 页
                  {overlay.visualPrescreenSummary.c1CacheHits > 0 ? ` · C1 命中 ${overlay.visualPrescreenSummary.c1CacheHits}` : ''}
                </span>
              )}
              {overlay.templateMatchSummary && (
                <span>
                  模板先验：{overlay.templateMatchSummary.templateId} ({overlay.templateMatchSummary.matchStatus}, 相似度 {(overlay.templateMatchSummary.matchScore * 100).toFixed(0)}%{overlay.templateMatchSummary.fallbackToDynamic ? ' · 已回退动态路径' : ''})
                </span>
              )}
            </div>
          )}

          {costAttr && (
            <div className="wb-hairline-grid grid grid-cols-2 md:grid-cols-4 text-[12px]">
              <div className="wb-hairline-cell px-3 py-2">
                <div className="wb-meta">远端模型调用</div>
                <div className="font-semibold wb-num text-ink-900">
                  实际 {costAttr.actualRemoteCalls} / 计划 {costAttr.plannedCalls}
                  {costAttr.plannedNaiveCalls > costAttr.plannedCalls
                    ? `（原双侧 ${costAttr.plannedNaiveCalls}）`
                    : ''}
                </div>
              </div>
              <div className="wb-hairline-cell px-3 py-2">
                <div className="wb-meta">ROI 与像素缩减</div>
                <div className="font-semibold wb-num text-ink-900">
                  ROI {costAttr.roiCalls} · 整页 {costAttr.fullPageCalls} · 像素降 {costAttr.inputPixelReductionPct}%
                </div>
              </div>
              <div className="wb-hairline-cell px-3 py-2">
                <div className="wb-meta">复用与合并</div>
                <div className="font-semibold wb-num text-ink-900">
                  缓存 {costAttr.cacheHits}（L1:{costAttr.l1CacheHits}/L2:{costAttr.l2CacheHits}）· 合并 {costAttr.singleFlightCoalesced}
                  {costAttr.checkpointResumedUnits > 0 ? ` · 断点 ${costAttr.checkpointResumedUnits}` : ''}
                </div>
              </div>
              <div className="wb-hairline-cell px-3 py-2">
                <div className="wb-meta">单侧优化与耗时</div>
                <div className="font-semibold wb-num text-ink-900">
                  单侧 {costAttr.singleSideCalls} / 双侧 {costAttr.dualSideCalls}
                  {timingSep ? ` · ${Math.round(timingSep.taskExtraElapsedMs)} ms` : ''}
                </div>
              </div>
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
                        {item.counterpartPageNo && item.counterpartPageNo !== item.pageNo
                          ? ` ↔ P${item.counterpartPageNo}`
                          : ''}
                      </span>
                      <span className="wb-badge">{formatScopeBadge(item.coverageScope)}</span>
                      {item.singleSideSelected && <span className="wb-badge wb-badge-brand">单侧</span>}
                      {item.resumedFromCheckpoint && <span className="wb-badge wb-badge-success">断点复用</span>}
                      {item.coalesced && <span className="wb-badge wb-badge-success">在途合并</span>}
                      <span className={`wb-badge ${item.ok ? 'wb-badge-success' : 'wb-badge-warning'}`}>
                        {item.status}
                      </span>
                      <span className="wb-mono text-ink-500">{item.profile}</span>
                    </div>
                    <div className="wb-mono text-[12px] text-ink-500">
                      {Math.round(item.elapsedMs)} ms
                      {item.cacheHit ? ` · ${String(item.cacheTier || 'CACHE').toUpperCase()}` : ''}
                      {item.regionRender && !item.regionRender.isFullPage
                        ? ` · ${item.regionRender.widthPx}×${item.regionRender.heightPx} (${item.regionRender.dpi}DPI)`
                        : ''}
                      {item.regionRender?.pdfCropRect && !item.regionRender.isFullPage
                        ? ` · ROI[${item.regionRender.pdfCropRect.map((n) => Math.round(n)).join(',')}]`
                        : ''}
                      {item.regionRender?.mappingReversible === false ? ' · 坐标不可逆' : ''}
                      {' · '}
                      {item.requestId}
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
                        <div className="space-y-1.5">
                          {pg.tables.map((tbl, tIdx) => {
                            const hasRows = Array.isArray(tbl.rows) && tbl.rows.length > 0;
                            const formatTag = tbl.markdown
                              ? 'Markdown 原文'
                              : tbl.html
                                ? 'HTML 原文'
                                : '表格片段';
                            return (
                              <div key={tIdx} className="space-y-1">
                                <div className="flex flex-wrap items-center gap-1.5 text-[12px] text-ink-500">
                                  <span className="wb-badge">{formatTag}</span>
                                  {!hasRows && (
                                    <span>（当前仅展示模型原始表格文本，结构化单元格矩阵暂未解析）</span>
                                  )}
                                </div>
                                <pre className="bg-brand-50/30 border border-brand-200/60 rounded-none p-2 text-[12px] wb-mono text-ink-800 whitespace-pre-wrap max-h-40 overflow-auto">
                                  {tbl.markdown || tbl.html || '[已检测到表格块，无原始文本]'}
                                </pre>
                              </div>
                            );
                          })}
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

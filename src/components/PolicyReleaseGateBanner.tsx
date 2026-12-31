import React from 'react';
import {
  AlertTriangle,
  Archive,
  Ban,
  CheckCircle2,
  ClipboardCheck,
  Layers,
  Loader2,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
} from 'lucide-react';
import type { EnginePhase } from '../utils/pdfCompareHelpers';
import { PdfWorkspaceMode } from '../utils/pdfWorkspaceHelpers';
import { StopCompareButton } from './StopCompareButton';

export interface PolicyReleaseGateBannerProps {
  workspaceMode: Extract<PdfWorkspaceMode, 'policy-verify' | 'manual-verify'>;
  enginePhase: EnginePhase;
  verdictLabel: string;
  blockerTotal: number;
  majorAndSealCount: number;
  matchedCoreCount: number;
  totalCoreCount: number;
  exemptedCount: number;
  verifyDone: boolean;
  cancellingCompare?: boolean;
  onStopCompare?: () => void;
  onRetryCompare?: () => void;
  onScrollToMatrix: () => void;
  onScrollToWorkbench: () => void;
  onSaveVerificationRecord: () => void;
  onGoToRecords: () => void;
  onGoToBatch: () => void;
}

export const PolicyReleaseGateBanner: React.FC<PolicyReleaseGateBannerProps> = ({
  workspaceMode,
  enginePhase,
  verdictLabel,
  blockerTotal,
  majorAndSealCount,
  matchedCoreCount,
  totalCoreCount,
  exemptedCount,
  verifyDone,
  cancellingCompare = false,
  onStopCompare,
  onRetryCompare,
  onScrollToMatrix,
  onScrollToWorkbench,
  onSaveVerificationRecord,
  onGoToRecords,
  onGoToBatch,
}) => {
  const isPolicy = workspaceMode === 'policy-verify';
  const isRunning = enginePhase === 'running';
  const isCancelled = enginePhase === 'cancelled';
  const isFailed = enginePhase === 'failed';
  const isBlocked = !isRunning && !isCancelled && (isFailed || blockerTotal > 0);
  const isReview = !isRunning && !isCancelled && !isBlocked && majorAndSealCount > 0;
  const isPass = !isRunning && !isCancelled && !isBlocked && !isReview && verifyDone;

  const gateTitle = isRunning
    ? '合规终验引擎执行中'
    : isCancelled
      ? '比对已主动停止 · 未产生终验结论'
      : isBlocked
        ? isFailed
          ? '核验异常 · 暂缓放行（Fail-Closed）'
          : `阻断退回 · 存在 ${blockerTotal} 项致命差异`
        : isReview
          ? `待人工复核 · 存在 ${majorAndSealCount} 项严重/签章关注点`
          : isPass
            ? '准予放行 · 合规终验通过'
            : `当前状态 · ${verdictLabel}`;

  const bannerTone = isBlocked
    ? 'border-danger-line bg-danger-soft/55'
    : isReview
      ? 'border-warning-line bg-warning-soft/45'
      : isPass
        ? 'border-success-line bg-success-soft/45'
        : 'border-border-strong bg-surface-0/80';

  const icon = isRunning ? (
    <Loader2 className="w-5 h-5 text-brand-600 animate-spin shrink-0" />
  ) : isCancelled ? (
    <Ban className="w-5 h-5 text-ink-500 shrink-0" />
  ) : isBlocked ? (
    <ShieldAlert className="w-5 h-5 text-danger shrink-0" />
  ) : isReview ? (
    <AlertTriangle className="w-5 h-5 text-warning shrink-0" />
  ) : isPass ? (
    <ShieldCheck className="w-5 h-5 text-success shrink-0" />
  ) : (
    <CheckCircle2 className="w-5 h-5 text-brand-600 shrink-0" />
  );

  return (
    <section
      aria-label="业务合规准出终裁横幅"
      className={`glass-panel border px-5 sm:px-6 py-4 space-y-3.5 ${bannerTone}`}
    >
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-start gap-3 min-w-0">
          <div className="mt-0.5">{icon}</div>
          <div className="space-y-0.5 min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <span className="wb-card-title text-[15.5px] text-ink-900">{gateTitle}</span>
              <span className="wb-badge wb-badge-brand">
                {isPolicy ? '电子保单出单准出门禁' : '产品说明书发布准出门禁'}
              </span>
            </div>
            <p className="wb-meta text-[12.5px] text-ink-600">
              {isPolicy
                ? '遵循「一票否决（Fail-Closed）」准出标准：核心字段、附险保障表、现金价值表与国密签章须全部通过或完成白名单豁免后方可归档放行。'
                : '遵循产品说明书核验标准：聚焦 10 项核心字段、上下标公式与跨页续表完整性，确认无阻断差异后归档留证。'}
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2 shrink-0">
          {isRunning && onStopCompare && (
            <StopCompareButton
              onStop={onStopCompare}
              cancelling={cancellingCompare}
              size="md"
            />
          )}
          {isCancelled && onRetryCompare && (
            <button
              type="button"
              onClick={onRetryCompare}
              className="wb-btn-primary"
            >
              <RefreshCw className="w-4 h-4" />
              <span>重新比对</span>
            </button>
          )}
          <button
            type="button"
            onClick={onSaveVerificationRecord}
            className={verifyDone ? 'wb-btn-primary' : 'wb-btn-secondary'}
          >
            <Archive className="w-4 h-4" />
            <span>归档至验收台账</span>
          </button>
          <button type="button" onClick={onGoToRecords} className="wb-btn-secondary">
            <ClipboardCheck className="w-4 h-4" />
            <span>验收台账</span>
          </button>
          {isPolicy && (
            <button type="button" onClick={onGoToBatch} className="wb-btn-ghost">
              <Layers className="w-4 h-4" />
              <span>批量核验</span>
            </button>
          )}
        </div>
      </div>

      {/* 4 Clickable Compliance Gate Checkpoints */}
      <div className="flex flex-wrap items-center gap-2 pt-2 border-t border-border-subtle/75">
        <span className="wb-meta text-[12px] text-ink-500 mr-1">准出检查点：</span>
        <button
          type="button"
          onClick={onScrollToMatrix}
          className={`wb-badge wb-num cursor-pointer hover:opacity-90 ${
            totalCoreCount > 0 && matchedCoreCount === totalCoreCount
              ? 'wb-badge-success'
              : 'wb-badge-warning'
          }`}
        >
          核心字段 {matchedCoreCount}/{totalCoreCount}
        </button>
        <button
          type="button"
          onClick={onScrollToWorkbench}
          className={`wb-badge wb-num cursor-pointer hover:opacity-90 ${
            blockerTotal > 0 ? 'wb-badge-danger' : 'wb-badge-success'
          }`}
        >
          致命阻断 {blockerTotal}
        </button>
        <button
          type="button"
          onClick={onScrollToWorkbench}
          className={`wb-badge wb-num cursor-pointer hover:opacity-90 ${
            majorAndSealCount > 0 ? 'wb-badge-warning' : 'wb-badge-success'
          }`}
        >
          {isPolicy ? `严重 / 签章 ${majorAndSealCount}` : `严重 / 续表 ${majorAndSealCount}`}
        </button>
        <button
          type="button"
          onClick={onScrollToMatrix}
          className="wb-badge wb-badge-brand wb-num cursor-pointer hover:opacity-90"
        >
          白名单豁免 {exemptedCount}
        </button>
      </div>
    </section>
  );
};

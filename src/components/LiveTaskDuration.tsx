import React from 'react';
import { useLiveNow } from '../hooks/useLiveNow';
import {
  computeTaskElapsedMs,
  formatTaskDuration,
  isTaskRunningStatus,
  isTaskWaitingStatus,
} from '../utils/taskDuration';

export interface LiveTaskDurationProps {
  status?: string | null;
  startedAt?: string | null;
  createdAt?: string | null;
  finishedAt?: string | null;
  durationMs?: number | null;
  prefix?: string;
  className?: string;
}

/**
 * Unified backend-anchored task elapsed-time indicator.
 * - Ticks live every 1s ONLY while `status` is actively executing (`running` / `RUNNING` / `in_progress` / `CANCELLING`).
 * - Waiting/queued items (`PENDING` / `QUEUED`) stay idle (`—`) until execution actually starts.
 * - Stops immediately upon completion and renders the authoritative total duration.
 */
export const LiveTaskDuration: React.FC<LiveTaskDurationProps> = ({
  status,
  startedAt,
  createdAt,
  finishedAt,
  durationMs,
  prefix,
  className = '',
}) => {
  const running = isTaskRunningStatus(status);
  const waiting = isTaskWaitingStatus(status);
  const nowMs = useLiveNow(running, 1000);

  const elapsedMs = computeTaskElapsedMs({
    status,
    startedAt,
    createdAt,
    finishedAt,
    durationMs,
    nowMs,
  });

  const formatted = formatTaskDuration(elapsedMs, { live: running });

  return (
    <span
      className={`wb-num inline-flex items-center gap-1 ${running ? 'text-brand-700 font-medium' : ''} ${className}`}
      title={
        running
          ? '基于后端任务启动时间实时计时'
          : waiting
            ? '排队等待中，尚未开始计时'
            : '任务实际总耗时'
      }
    >
      {prefix && <span>{prefix}</span>}
      <span>{formatted}</span>
    </span>
  );
};

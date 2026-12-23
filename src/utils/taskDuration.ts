/**
 * Unified, backend-anchored task elapsed-time calculation and formatting utilities.
 *
 * Guarantees:
 * - Only actively executing tasks (`running` / `in_progress` / `cancelling`) tick live;
 *   waiting/queued tasks (`pending` / `queued`) return `null` (`—`) and never tick
 *   using batch `createdAt` before execution actually begins.
 * - Running tasks anchor to backend `startedAt` (fallback `createdAt` for single-task
 *   records without a separate `startedAt`) so page refresh, route navigation, or
 *   re-entering the app preserves exact continuity.
 * - Completed/terminal tasks stop ticking and display authoritative backend `durationMs`
 *   (fallback `finishedAt - startedAt`) so frontend and backend totals stay 100% consistent.
 * - Naive ISO timestamps lacking timezone designators are normalized as UTC to prevent
 *   client timezone offset drift.
 */

const RUNNING_STATUS_SET = new Set([
  'running',
  'in_progress',
  'cancelling',
]);

const WAITING_STATUS_SET = new Set([
  'queued',
  'pending',
]);

export interface TaskTimingInput {
  status?: string | null;
  startedAt?: string | null;
  createdAt?: string | null;
  finishedAt?: string | null;
  durationMs?: number | null;
  nowMs?: number;
}

/**
 * Parse an ISO-8601 timestamp string into epoch milliseconds.
 * Naive ISO timestamps (e.g. `2026-12-21T03:00:00`) are interpreted as UTC.
 */
export function parseUtcTimestampMs(ts?: string | null): number | null {
  if (!ts) return null;
  const trimmed = ts.trim();
  if (!trimmed) return null;
  // Normalize space separator to T and append Z if no timezone designator is present
  const isoLike = trimmed.includes('T') ? trimmed : trimmed.replace(' ', 'T');
  const hasTz = /[zZ]|[+-]\d{2}:?\d{2}$/.test(isoLike);
  const parsed = Date.parse(hasTz ? isoLike : `${isoLike}Z`);
  return Number.isFinite(parsed) ? parsed : null;
}

export function isTaskRunningStatus(status?: string | null): boolean {
  if (!status) return false;
  return RUNNING_STATUS_SET.has(status.trim().toLowerCase());
}

export function isTaskWaitingStatus(status?: string | null): boolean {
  if (!status) return false;
  return WAITING_STATUS_SET.has(status.trim().toLowerCase());
}

/**
 * Compute authoritative elapsed milliseconds for either an in-progress or completed task.
 */
export function computeTaskElapsedMs(input: TaskTimingInput): number | null {
  if (isTaskWaitingStatus(input.status)) {
    return null;
  }

  const running = isTaskRunningStatus(input.status);
  const startMs =
    parseUtcTimestampMs(input.startedAt) ?? parseUtcTimestampMs(input.createdAt);

  if (running) {
    if (startMs !== null) {
      const now = typeof input.nowMs === 'number' ? input.nowMs : Date.now();
      return Math.max(0, now - startMs);
    }
    if (typeof input.durationMs === 'number' && Number.isFinite(input.durationMs) && input.durationMs >= 0) {
      return input.durationMs;
    }
    return null;
  }

  // Terminal state: prefer backend authoritative durationMs when positive
  if (typeof input.durationMs === 'number' && Number.isFinite(input.durationMs) && input.durationMs > 0) {
    return input.durationMs;
  }

  // Fallback to exact finishedAt - startedAt delta
  const endMs = parseUtcTimestampMs(input.finishedAt);
  if (startMs !== null && endMs !== null) {
    return Math.max(0, endMs - startMs);
  }

  if (typeof input.durationMs === 'number' && Number.isFinite(input.durationMs) && input.durationMs === 0) {
    return 0;
  }

  return null;
}

/**
 * Format duration milliseconds into a clean human-readable string.
 * - `live: true` ticks cleanly at 1-second resolution (`12s`, `2m 05s`, `1h 03m 12s`).
 * - `live: false` formats completed totals consistently with backend reports (`420ms`, `2.4s`, `2m 5s`).
 */
export function formatTaskDuration(
  ms: number | null | undefined,
  options?: { live?: boolean }
): string {
  if (ms === null || ms === undefined || !Number.isFinite(ms) || ms < 0) {
    return '—';
  }

  const live = Boolean(options?.live);

  if (live) {
    const totalSec = Math.floor(ms / 1000);
    if (totalSec < 60) return `${totalSec}s`;
    const hours = Math.floor(totalSec / 3600);
    const mins = Math.floor((totalSec % 3600) / 60);
    const secs = totalSec % 60;
    if (hours > 0) {
      return `${hours}h ${String(mins).padStart(2, '0')}m ${String(secs).padStart(2, '0')}s`;
    }
    return `${mins}m ${String(secs).padStart(2, '0')}s`;
  }

  if (ms < 1000) {
    return `${Math.round(ms)}ms`;
  }
  if (ms < 60_000) {
    return `${(ms / 1000).toFixed(1)}s`;
  }
  const totalSec = Math.round(ms / 1000);
  const hours = Math.floor(totalSec / 3600);
  const mins = Math.floor((totalSec % 3600) / 60);
  const secs = totalSec % 60;
  if (hours > 0) {
    return `${hours}h ${mins}m ${secs}s`;
  }
  return `${mins}m ${secs}s`;
}

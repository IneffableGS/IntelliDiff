import { useCallback, useEffect, useRef, useState } from 'react';
import { apiJson } from '../utils/api';
import type { HomeSummaryPayload } from '../types/home';

const ACTIVE_POLL_MS = 9_000;
const IDLE_POLL_MS = 45_000;
const BASE_BACKOFF_MS = 10_000;
const MAX_BACKOFF_MS = 60_000;
const MANUAL_REFRESH_COOLDOWN_MS = 2_500;
const JITTER_RATIO = 0.15;

function withJitter(baseMs: number): number {
  const spread = baseMs * JITTER_RATIO;
  return Math.max(1_000, Math.round(baseMs + (Math.random() * 2 - 1) * spread));
}

export interface UseHomeSummaryResult {
  data: HomeSummaryPayload | null;
  loading: boolean;
  refreshing: boolean;
  error: string | null;
  isStale: boolean;
  lastFetchedAt: number | null;
  nextPollMs: number;
  refresh: (manual?: boolean) => void;
}

/**
 * Adaptive polling hook for `GET /api/v1/home/summary`:
 * - Active tasks running: polls every 9s
 * - Idle: polls every 45s
 * - Hidden tab: pauses polling; refreshes immediately on visibility restore / focus
 * - Errors: exponential backoff (10s -> 20s -> 40s -> 60s), preserves last valid snapshot as stale
 * - Manual refresh: bypasses backend TTL cache (`?refresh=1`)
 * - Strict cancellation: avoids overlapping requests and post-unmount state updates
 */
export function useHomeSummary(): UseHomeSummaryResult {
  const [data, setData] = useState<HomeSummaryPayload | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [refreshing, setRefreshing] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);
  const [isStale, setIsStale] = useState<boolean>(false);
  const [lastFetchedAt, setLastFetchedAt] = useState<number | null>(null);
  const [nextPollMs, setNextPollMs] = useState<number>(IDLE_POLL_MS);

  const mountedRef = useRef(true);
  const abortRef = useRef<AbortController | null>(null);
  const timerRef = useRef<number | null>(null);
  const failCountRef = useRef(0);
  const hasActiveRef = useRef(false);
  const hasDataRef = useRef(false);
  const lastManualRefreshRef = useRef(0);

  const clearTimer = useCallback(() => {
    if (timerRef.current !== null) {
      window.clearTimeout(timerRef.current);
      timerRef.current = null;
    }
  }, []);

  const fetchSummary = useCallback(
    async (manual = false) => {
      if (!mountedRef.current) return;
      if (manual) {
        const now = Date.now();
        if (now - lastManualRefreshRef.current < MANUAL_REFRESH_COOLDOWN_MS) {
          return;
        }
        lastManualRefreshRef.current = now;
      }
      clearTimer();
      abortRef.current?.abort();
      const controller = new AbortController();
      abortRef.current = controller;

      if (manual || hasDataRef.current) {
        setRefreshing(true);
      } else {
        setLoading(true);
      }

      let scheduledDelay = hasActiveRef.current ? ACTIVE_POLL_MS : IDLE_POLL_MS;

      try {
        const url = manual ? '/api/v1/home/summary?refresh=1' : '/api/v1/home/summary';
        const { response, data: body } = await apiJson<{
          data?: HomeSummaryPayload;
          error?: { message?: string };
        }>(url, {
          signal: controller.signal,
        });

        if (!mountedRef.current || controller.signal.aborted) return;

        if (!response.ok || !body?.data) {
          throw new Error(body?.error?.message || `首页聚合接口响应异常（HTTP ${response.status}）`);
        }

        const payload = body.data;
        hasActiveRef.current = Boolean(payload.activeOperations?.hasActiveTasks);
        hasDataRef.current = true;
        failCountRef.current = 0;

        setData(payload);
        setError(null);
        setIsStale(false);
        setLastFetchedAt(Date.now());
        scheduledDelay = withJitter(hasActiveRef.current ? ACTIVE_POLL_MS : IDLE_POLL_MS);
      } catch (err) {
        if (!mountedRef.current || controller.signal.aborted) return;
        const msg = err instanceof Error ? err.message : '无法加载首页态势数据';
        failCountRef.current += 1;
        setError(msg);
        if (hasDataRef.current) {
          setIsStale(true);
        }
        scheduledDelay = withJitter(
          Math.min(
            MAX_BACKOFF_MS,
            BASE_BACKOFF_MS * Math.pow(2, Math.max(0, failCountRef.current - 1))
          )
        );
      } finally {
        if (mountedRef.current && !controller.signal.aborted) {
          setLoading(false);
          setRefreshing(false);
          setNextPollMs(scheduledDelay);
          if (document.visibilityState === 'visible') {
            timerRef.current = window.setTimeout(() => {
              void fetchSummary(false);
            }, scheduledDelay);
          }
        }
      }
    },
    [clearTimer]
  );

  useEffect(() => {
    mountedRef.current = true;
    void fetchSummary(false);

    const handleVisibility = () => {
      if (!mountedRef.current) return;
      if (document.visibilityState === 'hidden') {
        clearTimer();
      } else {
        void fetchSummary(false);
      }
    };

    const handleFocus = () => {
      if (!mountedRef.current || document.visibilityState !== 'visible') return;
      void fetchSummary(false);
    };

    document.addEventListener('visibilitychange', handleVisibility);
    window.addEventListener('focus', handleFocus);

    return () => {
      mountedRef.current = false;
      clearTimer();
      abortRef.current?.abort();
      document.removeEventListener('visibilitychange', handleVisibility);
      window.removeEventListener('focus', handleFocus);
    };
  }, [clearTimer, fetchSummary]);

  const refresh = useCallback(
    (manual = true) => {
      void fetchSummary(manual);
    },
    [fetchSummary]
  );

  return {
    data,
    loading,
    refreshing,
    error,
    isStale,
    lastFetchedAt,
    nextPollMs,
    refresh,
  };
}

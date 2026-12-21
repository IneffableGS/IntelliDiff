import { useEffect, useState } from 'react';

/**
 * Shared 1-second reactive clock that ticks ONLY when `active` is true,
 * and immediately resyncs on tab visibility restoration so timers stay exact.
 */
export function useLiveNow(active: boolean, intervalMs = 1000): number {
  const [nowMs, setNowMs] = useState<number>(() => Date.now());

  useEffect(() => {
    if (!active) return;
    setNowMs(Date.now());

    const timer = window.setInterval(() => {
      setNowMs(Date.now());
    }, intervalMs);

    const handleVisibility = () => {
      if (document.visibilityState === 'visible') {
        setNowMs(Date.now());
      }
    };
    document.addEventListener('visibilitychange', handleVisibility);

    return () => {
      window.clearInterval(timer);
      document.removeEventListener('visibilitychange', handleVisibility);
    };
  }, [active, intervalMs]);

  return nowMs;
}

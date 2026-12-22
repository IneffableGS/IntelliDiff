import React, { useEffect, useRef, useState } from 'react';
import {
  CardRectCss,
  LandscapeLiquidGlassRenderer,
  LoginRenderMode,
  LoginSceneDiagnostics,
} from './LandscapeLiquidGlassRenderer';

interface LoginSceneCanvasProps {
  /** Ref to the sharp right-angle login card DOM element whose bounds drive real-time glass refraction. */
  cardRef: React.RefObject<HTMLElement | null>;
  /** Optional callback notifying parent of active rendering mode ('webgl' | 'canvas2d' | 'static-clear'). */
  onRenderModeChange?: (mode: LoginRenderMode) => void;
}

declare global {
  interface Window {
    __INTELLIDIFF_LOGIN_DEBUG__?: () => LoginSceneDiagnostics | null;
  }
}

/**
 * Full-viewport fixed canvas host that binds the unified dynamic landscape &
 * Clear Liquid Glass refraction engine to the actual DOM geometry of the login card.
 *
 * Strictly `pointer-events: none` and `aria-hidden="true"` so visual rendering
 * never intercepts mouse, touch, or keyboard interactions with the login form.
 */
export const LoginSceneCanvas: React.FC<LoginSceneCanvasProps> = ({
  cardRef,
  onRenderModeChange,
}) => {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const rendererRef = useRef<LandscapeLiquidGlassRenderer | null>(null);
  const [renderMode, setRenderMode] = useState<LoginRenderMode>('static-clear');
  const [reducedMotion, setReducedMotion] = useState<boolean>(() => {
    if (typeof window === 'undefined' || !window.matchMedia) return false;
    return window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  });

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;

    const mql = window.matchMedia('(prefers-reduced-motion: reduce)');
    const initialReduced = mql.matches;
    setReducedMotion(initialReduced);

    // Optional query override strictly for automated Canvas 2D fallback verification
    const params = new URLSearchParams(window.location.search);
    const forced = params.get('loginRenderer');
    const forceMode =
      forced === 'canvas2d' || forced === 'webgl' ? forced : undefined;

    const readCardRect = (): CardRectCss | null => {
      const el = cardRef.current;
      if (!el) return null;
      const r = el.getBoundingClientRect();
      const computedOpacity = Number.parseFloat(getComputedStyle(el).opacity || '1');
      return {
        left: r.left,
        top: r.top,
        width: r.width,
        height: r.height,
        opacity: Number.isFinite(computedOpacity) ? computedOpacity : 1,
      };
    };

    const renderer = new LandscapeLiquidGlassRenderer({
      canvas,
      getCardRect: readCardRect,
      reducedMotion: initialReduced,
      forceMode,
      onModeChange: (nextMode) => {
        setRenderMode(nextMode);
        onRenderModeChange?.(nextMode);
      },
    });
    rendererRef.current = renderer;

    window.__INTELLIDIFF_LOGIN_DEBUG__ = () =>
      rendererRef.current ? rendererRef.current.getDiagnostics() : null;

    void renderer.start();

    // Pause cleanly when tab is hidden; resume seamlessly without time jump
    const handleVisibilityChange = () => {
      renderer.setPaused(document.visibilityState === 'hidden');
    };
    document.addEventListener('visibilitychange', handleVisibilityChange);

    // Respond to OS prefers-reduced-motion live changes
    const handleMotionChange = (e: MediaQueryListEvent) => {
      setReducedMotion(e.matches);
      renderer.setReducedMotion(e.matches);
    };
    mql.addEventListener('change', handleMotionChange);

    // Track viewport resize, zoom, scroll, and card layout changes (e.g., error banner / bootstrap field)
    const handleLayout = () => renderer.notifyLayoutChange();
    window.addEventListener('resize', handleLayout, { passive: true });
    window.addEventListener('scroll', handleLayout, { passive: true });

    let resizeObserver: ResizeObserver | null = null;
    if (typeof ResizeObserver !== 'undefined') {
      resizeObserver = new ResizeObserver(handleLayout);
      if (cardRef.current) {
        resizeObserver.observe(cardRef.current);
      }
      resizeObserver.observe(document.documentElement);
    }

    return () => {
      document.removeEventListener('visibilitychange', handleVisibilityChange);
      mql.removeEventListener('change', handleMotionChange);
      window.removeEventListener('resize', handleLayout);
      window.removeEventListener('scroll', handleLayout);
      resizeObserver?.disconnect();
      if (window.__INTELLIDIFF_LOGIN_DEBUG__) {
        delete window.__INTELLIDIFF_LOGIN_DEBUG__;
      }
      renderer.destroy();
      rendererRef.current = null;
    };
  }, [cardRef, onRenderModeChange]);

  return (
    <canvas
      ref={canvasRef}
      aria-hidden="true"
      data-login-scene-canvas="true"
      data-render-mode={renderMode}
      data-reduced-motion={reducedMotion ? 'true' : 'false'}
      className={`pointer-events-none fixed inset-0 z-0 h-full w-full select-none transition-opacity duration-300 ease-out ${renderMode === 'static-clear' ? 'opacity-0' : 'opacity-100'}`}
    />
  );
};

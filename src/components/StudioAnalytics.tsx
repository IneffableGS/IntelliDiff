import React, { useEffect, useId, useMemo, useState } from 'react';

export type StudioTone = 'brand' | 'success' | 'warning' | 'danger' | 'neutral';

export interface ChartPoint {
  x: number;
  y: number;
}

const TONE_VAR: Record<StudioTone, string> = {
  brand: 'var(--color-brand-600)',
  success: 'var(--color-success)',
  warning: 'var(--color-warning)',
  danger: 'var(--color-danger)',
  neutral: 'var(--color-ink-400)',
};

function prefersReducedMotion(): boolean {
  if (typeof window === 'undefined') return true;
  return Boolean(window.matchMedia?.('(prefers-reduced-motion: reduce)').matches);
}

/** Build a smooth midpoint cubic Bezier path connecting points. */
export function buildSmoothCubicPath(points: ChartPoint[]): string {
  if (points.length === 0) return '';
  if (points.length === 1) {
    return `M ${points[0].x.toFixed(2)},${points[0].y.toFixed(2)}`;
  }
  const segments: string[] = [`M ${points[0].x.toFixed(2)},${points[0].y.toFixed(2)}`];
  for (let i = 1; i < points.length; i += 1) {
    const prev = points[i - 1];
    const curr = points[i];
    const midX = (prev.x + curr.x) / 2;
    segments.push(
      `C ${midX.toFixed(2)},${prev.y.toFixed(2)} ${midX.toFixed(2)},${curr.y.toFixed(2)} ${curr.x.toFixed(2)},${curr.y.toFixed(2)}`
    );
  }
  return segments.join(' ');
}

export function buildSmoothAreaPath(points: ChartPoint[], baselineY: number): string {
  if (points.length < 2) return '';
  const line = buildSmoothCubicPath(points);
  const first = points[0];
  const last = points[points.length - 1];
  return `${line} L ${last.x.toFixed(2)},${baselineY.toFixed(2)} L ${first.x.toFixed(2)},${baselineY.toFixed(2)} Z`;
}

function useDrawTrigger(depsKey: string): boolean {
  const [drawn, setDrawn] = useState<boolean>(() => prefersReducedMotion());

  useEffect(() => {
    if (prefersReducedMotion()) {
      setDrawn(true);
      return;
    }
    setDrawn(false);
    let innerFrame = 0;
    const outerFrame = requestAnimationFrame(() => {
      innerFrame = requestAnimationFrame(() => {
        setDrawn(true);
      });
    });
    return () => {
      cancelAnimationFrame(outerFrame);
      if (innerFrame) cancelAnimationFrame(innerFrame);
    };
  }, [depsKey]);

  return drawn;
}

export const StudioSparkline: React.FC<{
  values: number[];
  tone?: StudioTone;
  ariaLabel?: string;
}> = ({ values, tone = 'brand', ariaLabel }) => {
  const rawId = useId();
  const gradId = `wb-spark-${rawId.replace(/[^a-zA-Z0-9_-]/g, '')}`;
  const strokeColor = TONE_VAR[tone];
  const drawn = useDrawTrigger(`${tone}:${values.join(',')}`);

  const points = useMemo<ChartPoint[]>(() => {
    if (values.length === 0) return [];
    const safeVals = values.map((v) => (Number.isFinite(v) ? v : 0));
    const min = Math.min(...safeVals);
    const max = Math.max(...safeVals);
    const span = max - min;
    if (safeVals.length === 1) {
      const y = safeVals[0] > 0 ? 13 : 24;
      return [
        { x: 0, y },
        { x: 200, y },
      ];
    }
    return safeVals.map((val, idx) => {
      const x = (idx * 200) / (safeVals.length - 1);
      const norm = span > 0 ? (val - min) / span : val > 0 ? 0.55 : 0.12;
      const y = 27 - norm * 22;
      return { x, y };
    });
  }, [values]);

  const linePath = useMemo(() => buildSmoothCubicPath(points), [points]);
  const areaPath = useMemo(() => buildSmoothAreaPath(points, 30), [points]);
  const lastPoint = points[points.length - 1];

  return (
    <svg
      viewBox="0 0 200 30"
      preserveAspectRatio="none"
      role={ariaLabel ? 'img' : undefined}
      aria-label={ariaLabel}
      aria-hidden={ariaLabel ? undefined : true}
      className="h-[30px] w-full overflow-visible block"
    >
      <defs>
        <linearGradient id={gradId} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor={strokeColor} stopOpacity={0.26} />
          <stop offset="100%" stopColor={strokeColor} stopOpacity={0} />
        </linearGradient>
      </defs>

      {points.length >= 2 ? (
        <>
          <path
            d={areaPath}
            fill={`url(#${gradId})`}
            style={{
              opacity: drawn ? 1 : 0,
              transition: 'opacity 700ms ease 250ms',
            }}
          />
          <path
            d={linePath}
            fill="none"
            stroke={strokeColor}
            strokeWidth="1.6"
            strokeLinecap="round"
            vectorEffect="non-scaling-stroke"
            pathLength={1}
            className={`wb-svg-draw ${drawn ? 'is-drawn' : ''}`}
          />
          {lastPoint && (
            <circle
              cx={lastPoint.x}
              cy={lastPoint.y}
              r="2.4"
              fill={strokeColor}
              style={{
                opacity: drawn ? 1 : 0,
                transition: 'opacity 400ms ease 500ms',
              }}
            />
          )}
        </>
      ) : (
        <line
          x1="0"
          y1="24"
          x2="200"
          y2="24"
          stroke={strokeColor}
          strokeOpacity="0.28"
          strokeWidth="1.2"
          strokeDasharray="4 4"
          vectorEffect="non-scaling-stroke"
        />
      )}
    </svg>
  );
};

export interface DualTrendChartProps {
  title: string;
  subtitle?: string;
  primaryLabel: string;
  primaryValues: number[];
  primaryTone?: StudioTone;
  secondaryLabel: string;
  secondaryValues: number[];
  secondaryTone?: StudioTone;
  labels?: string[];
  emptyText?: string;
}

export const StudioDualTrendChart: React.FC<DualTrendChartProps> = ({
  title,
  subtitle,
  primaryLabel,
  primaryValues,
  primaryTone = 'brand',
  secondaryLabel,
  secondaryValues,
  secondaryTone = 'success',
  labels = [],
  emptyText = '暂无可绘制的趋势记录，完成核验或批量任务后将自动呈现曲线。',
}) => {
  const rawId = useId();
  const safeId = rawId.replace(/[^a-zA-Z0-9_-]/g, '');
  const primaryGradId = `wb-trend-p-${safeId}`;
  const secondaryGradId = `wb-trend-s-${safeId}`;
  const primaryStroke = TONE_VAR[primaryTone];
  const secondaryStroke = TONE_VAR[secondaryTone];
  const drawn = useDrawTrigger(`${primaryValues.join(',')}|${secondaryValues.join(',')}`);

  const chartData = useMemo(() => {
    const count = Math.max(primaryValues.length, secondaryValues.length);
    if (count === 0) {
      return {
        primaryPts: [] as ChartPoint[],
        secondaryPts: [] as ChartPoint[],
        maxVal: 0,
      };
    }
    const normalizedPrimary =
      count === 1 ? [primaryValues[0] ?? 0, primaryValues[0] ?? 0] : primaryValues;
    const normalizedSecondary =
      count === 1 ? [secondaryValues[0] ?? 0, secondaryValues[0] ?? 0] : secondaryValues;
    const all = [...normalizedPrimary, ...normalizedSecondary].map((v) =>
      Number.isFinite(v) ? Math.max(0, v) : 0
    );
    const maxVal = Math.max(1, ...all) * 1.12;
    const effectiveCount = normalizedPrimary.length;

    const toPoints = (arr: number[]): ChartPoint[] =>
      arr.map((val, idx) => {
        const x = effectiveCount > 1 ? (idx * 600) / (effectiveCount - 1) : 300;
        const safe = Number.isFinite(val) ? Math.max(0, val) : 0;
        const y = 164 - (safe / maxVal) * 144;
        return { x, y };
      });

    return {
      primaryPts: toPoints(normalizedPrimary),
      secondaryPts: toPoints(normalizedSecondary),
      maxVal,
    };
  }, [primaryValues, secondaryValues]);

  const primaryLine = useMemo(
    () => buildSmoothCubicPath(chartData.primaryPts),
    [chartData.primaryPts]
  );
  const primaryArea = useMemo(
    () => buildSmoothAreaPath(chartData.primaryPts, 168),
    [chartData.primaryPts]
  );
  const secondaryLine = useMemo(
    () => buildSmoothCubicPath(chartData.secondaryPts),
    [chartData.secondaryPts]
  );
  const secondaryArea = useMemo(
    () => buildSmoothAreaPath(chartData.secondaryPts, 168),
    [chartData.secondaryPts]
  );
  const markerPt = chartData.primaryPts[chartData.primaryPts.length - 1];

  const firstLabel = labels[0] || '';
  const midLabel = labels.length > 2 ? labels[Math.floor(labels.length / 2)] : '';
  const lastLabel = labels.length > 1 ? labels[labels.length - 1] : '';

  return (
    <div className="glass-panel p-5 sm:p-6 flex flex-col justify-between gap-4">
      <div className="flex flex-wrap items-start justify-between gap-2.5">
        <div className="min-w-0">
          <div className="wb-card-title text-ink-900">{title}</div>
          {subtitle && <p className="wb-meta mt-1">{subtitle}</p>}
        </div>
        <div className="flex items-center gap-3.5 text-[13px] text-ink-600 shrink-0">
          <span className="inline-flex items-center gap-1.5">
            <span
              className="size-2.5 rounded-[3px] shrink-0"
              style={{ backgroundColor: primaryStroke }}
            />
            <span>{primaryLabel}</span>
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span
              className="size-2.5 rounded-[3px] shrink-0"
              style={{ backgroundColor: secondaryStroke }}
            />
            <span>{secondaryLabel}</span>
          </span>
        </div>
      </div>

      {chartData.primaryPts.length >= 2 ? (
        <div className="space-y-2">
          <div className="relative h-[176px] max-[820px]:h-[140px] w-full">
            <svg
              viewBox="0 0 600 176"
              preserveAspectRatio="none"
              className="h-full w-full overflow-visible block"
              role="img"
              aria-label={title}
            >
              <defs>
                <linearGradient id={primaryGradId} x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0%" stopColor={primaryStroke} stopOpacity={0.28} />
                  <stop offset="100%" stopColor={primaryStroke} stopOpacity={0} />
                </linearGradient>
                <linearGradient id={secondaryGradId} x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0%" stopColor={secondaryStroke} stopOpacity={0.18} />
                  <stop offset="100%" stopColor={secondaryStroke} stopOpacity={0} />
                </linearGradient>
              </defs>

              {[0, 1, 2, 3, 4].map((idx) => (
                <line
                  key={idx}
                  x1="0"
                  y1={14 + idx * 38.5}
                  x2="600"
                  y2={14 + idx * 38.5}
                  stroke="var(--color-border-strong)"
                  strokeOpacity="0.65"
                  strokeWidth="1"
                  vectorEffect="non-scaling-stroke"
                />
              ))}

              <path
                d={primaryArea}
                fill={`url(#${primaryGradId})`}
                style={{
                  opacity: drawn ? 1 : 0,
                  transition: 'opacity 850ms ease 400ms',
                }}
              />
              <path
                d={secondaryArea}
                fill={`url(#${secondaryGradId})`}
                style={{
                  opacity: drawn ? 1 : 0,
                  transition: 'opacity 850ms ease 520ms',
                }}
              />

              <path
                d={primaryLine}
                fill="none"
                stroke={primaryStroke}
                strokeWidth="2"
                strokeLinecap="round"
                vectorEffect="non-scaling-stroke"
                pathLength={1}
                className={`wb-svg-draw ${drawn ? 'is-drawn' : ''}`}
              />
              <path
                d={secondaryLine}
                fill="none"
                stroke={secondaryStroke}
                strokeWidth="1.6"
                strokeLinecap="round"
                vectorEffect="non-scaling-stroke"
                pathLength={1}
                style={{ transitionDelay: '180ms' }}
                className={`wb-svg-draw ${drawn ? 'is-drawn' : ''}`}
              />

              {markerPt && (
                <g
                  style={{
                    opacity: drawn ? 1 : 0,
                    transition: 'opacity 600ms ease 750ms',
                  }}
                >
                  <line
                    x1={markerPt.x}
                    y1={12}
                    x2={markerPt.x}
                    y2={168}
                    stroke={primaryStroke}
                    strokeOpacity="0.32"
                    strokeDasharray="4 4"
                    strokeWidth="1"
                    vectorEffect="non-scaling-stroke"
                  />
                  <circle
                    cx={markerPt.x}
                    cy={markerPt.y}
                    r="4"
                    fill="var(--color-surface-0)"
                    stroke={primaryStroke}
                    strokeWidth="2"
                  />
                </g>
              )}
            </svg>
          </div>
          {(firstLabel || lastLabel) && (
            <div className="flex items-center justify-between wb-count text-ink-500 pt-1 border-t border-border-subtle/70">
              <span className="truncate max-w-[32%]">{firstLabel}</span>
              {midLabel && <span className="truncate max-w-[32%]">{midLabel}</span>}
              <span className="truncate max-w-[32%] text-right">{lastLabel}</span>
            </div>
          )}
        </div>
      ) : (
        <div className="h-[176px] max-[820px]:h-[140px] flex items-center justify-center rounded-[3px] border border-dashed border-border-strong bg-surface-1/50 px-4 text-center wb-meta">
          {emptyText}
        </div>
      )}
    </div>
  );
};

export interface DistributionBarItem {
  label: string;
  count: number;
  pct: number;
  tone: StudioTone;
}

export const StudioDistributionBars: React.FC<{
  title: string;
  headerBadge?: React.ReactNode;
  items: DistributionBarItem[];
}> = ({ title, headerBadge, items }) => {
  const ready = useDrawTrigger(items.map((i) => `${i.label}:${i.pct}`).join(','));
  const maxPct = useMemo(
    () => Math.max(1, ...items.map((i) => i.pct)),
    [items]
  );

  return (
    <div className="glass-panel p-5 sm:p-6 flex flex-col justify-between gap-5">
      <div className="flex items-center justify-between gap-2">
        <div className="wb-card-title text-ink-900">{title}</div>
        {headerBadge}
      </div>

      <div className="space-y-4">
        {items.map((item) => {
          const stroke = TONE_VAR[item.tone];
          const relativeWidth = item.count > 0 ? Math.max(4, Math.round((item.pct / maxPct) * 100)) : 0;
          return (
            <div key={item.label} className="space-y-2">
              <div className="flex items-center justify-between gap-2 text-[13.5px]">
                <span className="text-ink-700 font-medium truncate">{item.label}</span>
                <span className="wb-data text-ink-900 shrink-0">
                  {item.count}
                  <span className="text-ink-500 font-normal ml-1.5">({item.pct}%)</span>
                </span>
              </div>
              <div className="h-2 w-full overflow-hidden rounded-[2px] bg-surface-3/90">
                <div
                  className="wb-bar-fill h-full rounded-[2px]"
                  style={{
                    width: ready ? `${relativeWidth}%` : '0%',
                    background: `linear-gradient(90deg, ${stroke}, color-mix(in srgb, ${stroke} 68%, #ffffff))`,
                  }}
                />
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
};

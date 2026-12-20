import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle,
  Columns2,
  Crosshair,
  Eye,
  Flame,
  ImageOff,
  Layers,
  Minus,
  Plus,
  RotateCcw,
  SplitSquareHorizontal,
  SplitSquareVertical,
  Zap,
  ZoomIn,
} from 'lucide-react';
import type { UnifiedComparisonResult } from '../../types/unifiedCompare';
import { GlassRadioGroup, type GlassRadioOption } from '../GlassRadioGroup';

interface ImageDiffViewerProps {
  result: UnifiedComparisonResult;
  highlightBbox?: number[] | null;
  onSelectBbox?: (bbox: number[]) => void;
}

type ImageViewMode = 'side-by-side' | 'curtain' | 'overlay' | 'heatmap' | 'one-up';
type BackdropTheme = 'checker' | 'dark' | 'light';
type CurtainOrientation = 'horizontal' | 'vertical';
type AlignAnchor = 'top-left' | 'center' | 'top-center';

const CHECKERBOARD_STYLE: React.CSSProperties = {
  backgroundColor: '#1e222a',
  backgroundImage:
    'linear-gradient(45deg, #2b303b 25%, transparent 25%), linear-gradient(-45deg, #2b303b 25%, transparent 25%), linear-gradient(45deg, transparent 75%, #2b303b 75%), linear-gradient(-45deg, transparent 75%, #2b303b 75%)',
  backgroundSize: '16px 16px',
  backgroundPosition: '0 0, 0 8px, 8px -8px, -8px 0px',
};

const ANCHOR_OBJECT_POS: Record<AlignAnchor, string> = {
  'top-left': 'object-left-top',
  center: 'object-center',
  'top-center': 'object-top',
};

export const ImageDiffViewer: React.FC<ImageDiffViewerProps> = ({
  result,
  highlightBbox,
  onSelectBbox,
}) => {
  const payload = result.extensions.image?.payload;
  const [viewMode, setViewMode] = useState<ImageViewMode>('side-by-side');
  const [backdrop, setBackdrop] = useState<BackdropTheme>('checker');
  const [zoom, setZoom] = useState(100);
  const [overlayOpacity, setOverlayOpacity] = useState(50);
  const [blinkActive, setBlinkActive] = useState(false);
  const [blinkIntervalMs, setBlinkIntervalMs] = useState<300 | 600 | 1000>(600);
  const [blinkShowTarget, setBlinkShowTarget] = useState(true);
  const [curtainPos, setCurtainPos] = useState(50);
  const [curtainOrientation, setCurtainOrientation] = useState<CurtainOrientation>('horizontal');
  const [alignAnchor, setAlignAnchor] = useState<AlignAnchor>('top-left');
  const [oneUpSide, setOneUpSide] = useState<'baseline' | 'target'>('target');
  const [spaceHeld, setSpaceHeld] = useState(false);
  const [showBoxes, setShowBoxes] = useState(true);
  const [syncScroll, setSyncScroll] = useState(true);
  const [crosshairOn, setCrosshairOn] = useState(true);
  const [loupeOn, setLoupeOn] = useState(false);
  const [hoverNorm, setHoverNorm] = useState<{ x: number; y: number } | null>(null);
  const [baseImgError, setBaseImgError] = useState(false);
  const [targImgError, setTargImgError] = useState(false);
  const [heatmapImgError, setHeatmapImgError] = useState(false);
  const [draggingCurtain, setDraggingCurtain] = useState(false);

  const leftScrollRef = useRef<HTMLDivElement | null>(null);
  const rightScrollRef = useRef<HTMLDivElement | null>(null);
  const scrollSyncLockRef = useRef<'left' | 'right' | null>(null);
  const curtainContainerRef = useRef<HTMLDivElement | null>(null);
  const viewportRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    setBaseImgError(false);
    setTargImgError(false);
    setHeatmapImgError(false);
    setHoverNorm(null);
  }, [result.taskId]);

  useEffect(() => {
    if (viewMode === 'heatmap' && !payload?.heatmapDataUri) {
      setViewMode('side-by-side');
    }
    if (viewMode !== 'overlay' && blinkActive) {
      setBlinkActive(false);
    }
  }, [viewMode, payload?.heatmapDataUri, blinkActive]);

  // Blink/Flicker timer in Overlay mode
  useEffect(() => {
    if (viewMode !== 'overlay' || !blinkActive) return;
    const id = window.setInterval(() => {
      setBlinkShowTarget((prev) => !prev);
    }, blinkIntervalMs);
    return () => window.clearInterval(id);
  }, [viewMode, blinkActive, blinkIntervalMs]);

  // Spacebar hold-to-flip in One-Up mode
  useEffect(() => {
    if (viewMode !== 'one-up') {
      setSpaceHeld(false);
      return;
    }
    const isEditable = (el: EventTarget | null) => {
      if (!(el instanceof HTMLElement)) return false;
      const tag = el.tagName;
      return tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || el.isContentEditable;
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.code === 'Space' && !isEditable(e.target)) {
        e.preventDefault();
        setSpaceHeld(true);
      }
    };
    const onKeyUp = (e: KeyboardEvent) => {
      if (e.code === 'Space') {
        setSpaceHeld(false);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    window.addEventListener('keyup', onKeyUp);
    return () => {
      window.removeEventListener('keydown', onKeyDown);
      window.removeEventListener('keyup', onKeyUp);
    };
  }, [viewMode]);

  useEffect(() => {
    if (!highlightBbox || highlightBbox.length !== 4) return;
    const raf = window.requestAnimationFrame(() => {
      const el = viewportRef.current?.querySelector<HTMLElement>('[data-focused-bbox="true"]');
      el?.scrollIntoView({ block: 'center', inline: 'center', behavior: 'smooth' });
    });
    return () => window.cancelAnimationFrame(raf);
  }, [highlightBbox, viewMode, zoom]);

  const handleSideScroll = useCallback(
    (source: 'left' | 'right') => {
      if (!syncScroll) return;
      if (scrollSyncLockRef.current && scrollSyncLockRef.current !== source) return;
      const fromEl = source === 'left' ? leftScrollRef.current : rightScrollRef.current;
      const toEl = source === 'left' ? rightScrollRef.current : leftScrollRef.current;
      if (!fromEl || !toEl) return;

      scrollSyncLockRef.current = source;
      const maxFromX = Math.max(1, fromEl.scrollWidth - fromEl.clientWidth);
      const maxFromY = Math.max(1, fromEl.scrollHeight - fromEl.clientHeight);
      const maxToX = Math.max(0, toEl.scrollWidth - toEl.clientWidth);
      const maxToY = Math.max(0, toEl.scrollHeight - toEl.clientHeight);
      toEl.scrollLeft = (fromEl.scrollLeft / maxFromX) * maxToX;
      toEl.scrollTop = (fromEl.scrollTop / maxFromY) * maxToY;

      window.requestAnimationFrame(() => {
        if (scrollSyncLockRef.current === source) {
          scrollSyncLockRef.current = null;
        }
      });
    },
    [syncScroll]
  );

  const updateCurtainFromPointer = useCallback(
    (clientX: number, clientY: number) => {
      const rect = curtainContainerRef.current?.getBoundingClientRect();
      if (!rect) return;
      if (curtainOrientation === 'vertical') {
        if (rect.height <= 0) return;
        const pct = Math.max(0, Math.min(100, ((clientY - rect.top) / rect.height) * 100));
        setCurtainPos(Math.round(pct));
      } else {
        if (rect.width <= 0) return;
        const pct = Math.max(0, Math.min(100, ((clientX - rect.left) / rect.width) * 100));
        setCurtainPos(Math.round(pct));
      }
    },
    [curtainOrientation]
  );

  const handleImagePointerMove = useCallback((e: React.PointerEvent<HTMLDivElement>) => {
    const rect = e.currentTarget.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) return;
    const nx = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
    const ny = Math.max(0, Math.min(1, (e.clientY - rect.top) / rect.height));
    setHoverNorm({ x: nx, y: ny });
  }, []);

  const baseW = Number(result.baselineArtifact?.width || 0);
  const baseH = Number(result.baselineArtifact?.height || 0);
  const targW = Number(result.targetArtifact?.width || 0);
  const targH = Number(result.targetArtifact?.height || 0);
  const dimensionMismatch = Boolean(baseW && baseH && targW && targH && (baseW !== targW || baseH !== targH));

  const cursorPixelCoord = useMemo(() => {
    if (!hoverNorm || !baseW || !baseH) return null;
    return {
      x: Math.round(hoverNorm.x * baseW),
      y: Math.round(hoverNorm.y * baseH),
    };
  }, [hoverNorm, baseW, baseH]);

  if (!payload) {
    return <div className="p-6 text-[13px] text-ink-500">缺少图像比对扩展数据</div>;
  }

  const { metrics, diffRegions, baselineDataUri, targetDataUri, heatmapDataUri, ocr } = payload;

  const modeOptions: GlassRadioOption<ImageViewMode>[] = [
    {
      value: 'side-by-side',
      label: (
        <span className="inline-flex items-center gap-1.5">
          <Columns2 className="w-3.5 h-3.5" />
          双栏同步
        </span>
      ),
    },
    {
      value: 'curtain',
      label: (
        <span className="inline-flex items-center gap-1.5">
          <SplitSquareHorizontal className="w-3.5 h-3.5" />
          卷帘
        </span>
      ),
    },
    {
      value: 'overlay',
      label: (
        <span className="inline-flex items-center gap-1.5">
          <Layers className="w-3.5 h-3.5" />
          叠加 / 频闪
        </span>
      ),
    },
    {
      value: 'heatmap',
      disabled: !heatmapDataUri,
      title: heatmapDataUri ? '查看像素差异热力图' : '当前图像未生成热力图',
      label: (
        <span className="inline-flex items-center gap-1.5">
          <Flame className="w-3.5 h-3.5" />
          像素热力
        </span>
      ),
    },
    {
      value: 'one-up',
      label: (
        <span className="inline-flex items-center gap-1.5">
          <Eye className="w-3.5 h-3.5" />
          单图瞬切
        </span>
      ),
    },
  ];

  const backdropStyle: React.CSSProperties | undefined =
    backdrop === 'checker'
      ? CHECKERBOARD_STYLE
      : backdrop === 'dark'
        ? { backgroundColor: '#16181d' }
        : { backgroundColor: '#f8fafc' };

  const isDarkStage = backdrop !== 'light';

  const renderBoxes = (interactive = true) => {
    if (!showBoxes || !diffRegions.length || !baseW || !baseH) return null;
    return (
      <div className="absolute inset-0 pointer-events-none">
        {diffRegions.map((reg, idx) => {
          const isFocused =
            highlightBbox &&
            highlightBbox.length === 4 &&
            Math.abs(highlightBbox[0] - reg.x) < 2 &&
            Math.abs(highlightBbox[1] - reg.y) < 2;
          const bboxArr = reg.bbox?.length === 4 ? reg.bbox : [reg.x, reg.y, reg.width, reg.height];
          return (
            <button
              key={idx}
              type="button"
              data-focused-bbox={isFocused ? 'true' : undefined}
              onClick={(e) => {
                if (!interactive || !onSelectBbox) return;
                e.stopPropagation();
                onSelectBbox(bboxArr);
              }}
              title={`差异区域 #${idx + 1} (${Math.round(reg.x)}, ${Math.round(reg.y)}) ${Math.round(reg.width)}×${Math.round(reg.height)}`}
              style={{
                left: `${(reg.x / baseW) * 100}%`,
                top: `${(reg.y / baseH) * 100}%`,
                width: `${(reg.width / baseW) * 100}%`,
                height: `${(reg.height / baseH) * 100}%`,
              }}
              className={`absolute border-2 transition-colors ${
                interactive && onSelectBbox ? 'pointer-events-auto cursor-pointer' : 'pointer-events-none'
              } ${
                isFocused
                  ? 'border-brand-500 bg-brand-500/25 z-10'
                  : 'border-danger bg-danger/12 hover:bg-danger/22'
              }`}
            />
          );
        })}
      </div>
    );
  };

  const renderCrosshairAndLoupe = (imgSrc: string | null | undefined) => {
    if (!hoverNorm) return null;
    return (
      <>
        {crosshairOn && (
          <div className="absolute inset-0 pointer-events-none z-20 overflow-hidden">
            <div
              className="absolute top-0 bottom-0 w-px bg-brand-500/75"
              style={{ left: `${hoverNorm.x * 100}%` }}
            />
            <div
              className="absolute left-0 right-0 h-px bg-brand-500/75"
              style={{ top: `${hoverNorm.y * 100}%` }}
            />
            <div
              className="absolute w-2.5 h-2.5 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-brand-500 bg-white/70"
              style={{ left: `${hoverNorm.x * 100}%`, top: `${hoverNorm.y * 100}%` }}
            />
          </div>
        )}
        {loupeOn && imgSrc && (
          <div
            className="absolute z-30 pointer-events-none w-28 h-28 rounded-full border-2 border-brand-500 shadow-lg overflow-hidden"
            style={{
              left: `clamp(58px, ${hoverNorm.x * 100}%, calc(100% - 58px))`,
              top: `clamp(58px, ${hoverNorm.y * 100}%, calc(100% - 58px))`,
              transform: 'translate(-50%, -125%)',
              backgroundImage: `url(${imgSrc})`,
              backgroundRepeat: 'no-repeat',
              backgroundSize: '300% 300%',
              backgroundPosition: `${hoverNorm.x * 100}% ${hoverNorm.y * 100}%`,
              imageRendering: 'pixelated',
            }}
          >
            <div className="absolute inset-0 flex items-center justify-center">
              <div className="w-2 h-2 border border-brand-500 bg-transparent" />
            </div>
          </div>
        )}
      </>
    );
  };

  const renderBrokenFallback = (label: string) => (
    <div className="p-8 bg-surface-1 border border-border-subtle text-center text-[12px] text-ink-500 flex flex-col items-center gap-2">
      <ImageOff className="w-5 h-5 text-ink-400" />
      <span>{label}加载失败或浏览器暂不支持该图像编码，指标与差异检视面板仍可正常查看。</span>
    </div>
  );

  const ocrSummaryText =
    ocr && typeof ocr === 'object'
      ? typeof ocr.summary === 'string'
        ? ocr.summary
        : typeof ocr.status === 'string'
          ? `OCR 状态：${ocr.status}`
          : null
      : null;

  const activeOneUpSide: 'baseline' | 'target' = spaceHeld
    ? oneUpSide === 'target'
      ? 'baseline'
      : 'target'
    : oneUpSide;

  const effectiveOverlayOpacity = blinkActive ? (blinkShowTarget ? 100 : 0) : overlayOpacity;
  const anchorClass = ANCHOR_OBJECT_POS[alignAnchor];

  return (
    <div className="flex flex-col h-full bg-surface-0 rounded-none">
      {/* Top Studio Toolbar */}
      <div className="px-3.5 py-2 border-b border-border-subtle bg-surface-1 flex items-center justify-between flex-wrap gap-2.5">
        <GlassRadioGroup
          ariaLabel="图像对比视图模式"
          value={viewMode}
          options={modeOptions}
          onChange={setViewMode}
        />

        <div className="flex items-center gap-2.5 flex-wrap text-[12px]">
          {/* Darkroom Backdrop Switcher */}
          <div
            className="inline-flex items-center border border-border-subtle bg-surface-0 rounded-[3px] overflow-hidden"
            role="group"
            aria-label="画布底色"
          >
            {(
              [
                { id: 'checker', label: '棋盘格' },
                { id: 'dark', label: '暗房' },
                { id: 'light', label: '纸白' },
              ] as const
            ).map((bg) => (
              <button
                key={bg.id}
                type="button"
                onClick={() => setBackdrop(bg.id)}
                className={`px-2 py-1 text-[11.5px] transition-colors ${
                  backdrop === bg.id
                    ? 'bg-brand-600 text-white font-medium'
                    : 'text-ink-600 hover:bg-surface-2'
                }`}
              >
                {bg.label}
              </button>
            ))}
          </div>

          {viewMode === 'side-by-side' && (
            <>
              <button
                type="button"
                role="switch"
                aria-checked={syncScroll}
                onClick={() => setSyncScroll((v) => !v)}
                className={`wb-switch ${syncScroll ? 'is-on' : ''}`}
              >
                <span className="wb-switch-knob" aria-hidden="true" />
                <span>同步滚动</span>
              </button>
              <button
                type="button"
                onClick={() => setCrosshairOn((v) => !v)}
                className={`wb-btn-secondary h-7 px-2 text-[11.5px] inline-flex items-center gap-1 ${
                  crosshairOn ? 'is-active' : ''
                }`}
                title="双栏同步十字准星与像素坐标追踪"
              >
                <Crosshair className="w-3.5 h-3.5" />
                <span>准星</span>
              </button>
              <button
                type="button"
                onClick={() => setLoupeOn((v) => !v)}
                className={`wb-btn-secondary h-7 px-2 text-[11.5px] inline-flex items-center gap-1 ${
                  loupeOn ? 'is-active' : ''
                }`}
                title="3x 像素放大镜"
              >
                <ZoomIn className="w-3.5 h-3.5" />
                <span>放大镜</span>
              </button>
            </>
          )}

          <button
            type="button"
            role="switch"
            aria-checked={showBoxes}
            onClick={() => setShowBoxes((v) => !v)}
            className={`wb-switch ${showBoxes ? 'is-on' : ''}`}
          >
            <span className="wb-switch-knob" aria-hidden="true" />
            <span>差异框 ({diffRegions.length})</span>
          </button>

          {/* Zoom Controls (50%–300%) */}
          <div className="flex items-center border border-border-subtle bg-surface-0 rounded-[3px] overflow-hidden">
            <button
              type="button"
              onClick={() => setZoom((z) => Math.max(50, z - 25))}
              disabled={zoom <= 50}
              className="p-1.5 hover:bg-surface-2 disabled:opacity-40 transition-colors"
              title="缩小"
              aria-label="缩小"
            >
              <Minus className="w-3.5 h-3.5 text-ink-700" />
            </button>
            <span className="px-2 wb-mono wb-num text-[12px] text-ink-800 border-x border-border-subtle min-w-[46px] text-center">
              {zoom}%
            </span>
            <button
              type="button"
              onClick={() => setZoom((z) => Math.min(300, z + 25))}
              disabled={zoom >= 300}
              className="p-1.5 hover:bg-surface-2 disabled:opacity-40 transition-colors"
              title="放大"
              aria-label="放大"
            >
              <Plus className="w-3.5 h-3.5 text-ink-700" />
            </button>
            <button
              type="button"
              onClick={() => setZoom(100)}
              disabled={zoom === 100}
              className="px-2 py-1 border-l border-border-subtle text-[12px] text-ink-600 hover:text-ink-900 hover:bg-surface-2 disabled:opacity-40 transition-colors inline-flex items-center gap-1"
              title="恢复适应比例 (100%)"
            >
              <RotateCcw className="w-3 h-3" />
              适应
            </button>
          </div>
        </div>
      </div>

      {/* Mode-Specific Secondary Control Bar */}
      {viewMode === 'overlay' && (
        <div className="px-3.5 py-2 border-b border-border-subtle bg-surface-0 flex items-center justify-between flex-wrap gap-3 text-[12px] text-ink-700">
          <div className="flex items-center gap-3 flex-wrap">
            <span className={blinkActive ? 'opacity-45' : ''}>目标图透明度</span>
            <input
              type="range"
              min={0}
              max={100}
              disabled={blinkActive}
              value={overlayOpacity}
              onChange={(e) => setOverlayOpacity(Number(e.target.value))}
              className="w-48 accent-[#2563eb] disabled:opacity-40"
            />
            <span className="wb-mono wb-num w-9">{effectiveOverlayOpacity}%</span>
          </div>

          <div className="flex items-center gap-2.5 flex-wrap">
            <button
              type="button"
              onClick={() => setBlinkActive((v) => !v)}
              className={`h-7 px-2.5 text-[12px] inline-flex items-center gap-1.5 rounded-[3px] border transition-colors ${
                blinkActive
                  ? 'border-brand-600 bg-brand-600 text-white font-medium'
                  : 'border-border-strong bg-surface-0 text-ink-700 hover:border-brand-500'
              }`}
            >
              <Zap className="w-3.5 h-3.5" />
              <span>{blinkActive ? '停止频闪' : '频闪对比 (Blink)'}</span>
            </button>
            {blinkActive && (
              <>
                <select
                  value={blinkIntervalMs}
                  onChange={(e) => setBlinkIntervalMs(Number(e.target.value) as 300 | 600 | 1000)}
                  className="wb-input h-7 px-2 text-[12px]"
                  aria-label="频闪间隔"
                >
                  <option value={300}>快 (300ms)</option>
                  <option value={600}>中 (600ms)</option>
                  <option value={1000}>慢 (1000ms)</option>
                </select>
                <span className="wb-badge wb-badge-brand wb-mono">
                  当前帧：{blinkShowTarget ? '目标图' : '基准图'}
                </span>
              </>
            )}
          </div>
        </div>
      )}

      {viewMode === 'curtain' && (
        <div className="px-3.5 py-2 border-b border-border-subtle bg-surface-0 flex items-center justify-between flex-wrap gap-3 text-[12px] text-ink-700">
          <div className="flex items-center gap-3 flex-wrap">
            <span>
              {curtainOrientation === 'horizontal'
                ? '水平卷帘（左：基准 / 右：目标）'
                : '垂直卷帘（上：基准 / 下：目标）'}
            </span>
            <input
              type="range"
              min={0}
              max={100}
              value={curtainPos}
              onChange={(e) => setCurtainPos(Number(e.target.value))}
              className="w-48 accent-[#2563eb]"
            />
            <span className="wb-mono wb-num">{curtainPos}%</span>
          </div>
          <div className="flex items-center gap-1.5">
            <button
              type="button"
              onClick={() => setCurtainOrientation('horizontal')}
              className={`wb-btn-secondary h-7 px-2 text-[11.5px] inline-flex items-center gap-1 ${
                curtainOrientation === 'horizontal' ? 'is-active' : ''
              }`}
            >
              <SplitSquareHorizontal className="w-3.5 h-3.5" />
              <span>水平</span>
            </button>
            <button
              type="button"
              onClick={() => setCurtainOrientation('vertical')}
              className={`wb-btn-secondary h-7 px-2 text-[11.5px] inline-flex items-center gap-1 ${
                curtainOrientation === 'vertical' ? 'is-active' : ''
              }`}
            >
              <SplitSquareVertical className="w-3.5 h-3.5" />
              <span>垂直</span>
            </button>
          </div>
        </div>
      )}

      {viewMode === 'one-up' && (
        <div className="px-3.5 py-2 border-b border-border-subtle bg-surface-0 flex items-center justify-between flex-wrap gap-3 text-[12px] text-ink-700">
          <div className="flex items-center gap-2">
            <span className="text-ink-600">当前显示：</span>
            <button
              type="button"
              onClick={() => setOneUpSide('baseline')}
              className={`h-7 px-2.5 rounded-[3px] border text-[12px] transition-colors ${
                activeOneUpSide === 'baseline'
                  ? 'border-brand-600 bg-brand-600 text-white font-medium'
                  : 'border-border-subtle bg-surface-0 text-ink-700 hover:bg-surface-2'
              }`}
            >
              基准图像 (A)
            </button>
            <button
              type="button"
              onClick={() => setOneUpSide('target')}
              className={`h-7 px-2.5 rounded-[3px] border text-[12px] transition-colors ${
                activeOneUpSide === 'target'
                  ? 'border-brand-600 bg-brand-600 text-white font-medium'
                  : 'border-border-subtle bg-surface-0 text-ink-700 hover:bg-surface-2'
              }`}
            >
              目标图像 (B)
            </button>
          </div>
          <span className="text-ink-500">
            按住 <kbd className="px-1.5 py-0.5 bg-surface-2 border border-border-strong rounded-[2px] wb-mono text-[11px] text-ink-800">Space</kbd> 键瞬时切换另一侧，松开立即还原
          </span>
        </div>
      )}

      {/* Dimension Mismatch Warning + Alignment Anchor Selector */}
      {dimensionMismatch && (
        <div className="px-3.5 py-1.5 border-b border-danger-line bg-danger-soft/50 text-[12px] text-danger flex items-center justify-between flex-wrap gap-2">
          <div className="flex items-center gap-1.5">
            <AlertTriangle className="w-3.5 h-3.5 shrink-0" />
            <span>
              分辨率不一致：基准 {baseW}×{baseH} vs 目标 {targW}×{targH}（Δ {targW - baseW >= 0 ? '+' : ''}{targW - baseW}×{targH - baseH >= 0 ? '+' : ''}{targH - baseH} px）
            </span>
          </div>
          {viewMode !== 'side-by-side' && viewMode !== 'heatmap' && (
            <div className="flex items-center gap-1.5 text-ink-800">
              <span className="text-[11.5px]">对齐锚点：</span>
              <select
                value={alignAnchor}
                onChange={(e) => setAlignAnchor(e.target.value as AlignAnchor)}
                className="wb-input h-6 px-1.5 text-[11.5px]"
                aria-label="叠加对齐锚点"
              >
                <option value="top-left">左上对齐</option>
                <option value="center">居中对齐</option>
                <option value="top-center">顶部居中</option>
              </select>
            </div>
          )}
        </div>
      )}

      {/* OCR Preview Banner if available */}
      {ocrSummaryText && (
        <div className="px-3.5 py-1.5 border-b border-border-subtle bg-surface-1 text-[12px] text-ink-700">
          {ocrSummaryText}
        </div>
      )}

      {/* Darkroom Canvas Viewport */}
      <div
        ref={viewportRef}
        style={backdropStyle}
        className="flex-1 overflow-auto p-4 min-h-[420px]"
      >
        {!baselineDataUri || !targetDataUri ? (
          <div className="p-8 bg-surface-0 border border-border-subtle rounded-none text-center text-[12px] text-ink-600">
            图像体积超过前端内联预览上限（4 MB）或格式不可直接在浏览器渲染，完整比对指标已在底部状态条与差异检视抽屉展示。
          </div>
        ) : viewMode === 'side-by-side' ? (
          <div className="grid grid-cols-1 xl:grid-cols-2 gap-4 items-start">
            {/* Baseline Pane */}
            <div className="space-y-1.5 min-w-0">
              <div
                className={`px-2.5 py-1.5 text-[12px] font-medium flex items-center justify-between gap-2 rounded-[2px] ${
                  isDarkStage
                    ? 'bg-black/55 text-white/90 border border-white/10'
                    : 'bg-surface-0 text-ink-800 border border-border-subtle'
                }`}
              >
                <span className="truncate">基准 · {String(result.baselineArtifact?.name || 'baseline')}</span>
                <span className="wb-mono wb-num opacity-75 shrink-0">
                  {baseW || '?'}×{baseH || '?'}
                </span>
              </div>
              <div
                ref={leftScrollRef}
                onScroll={() => handleSideScroll('left')}
                className="overflow-auto max-h-[600px] border border-white/10"
              >
                {baseImgError ? (
                  renderBrokenFallback('基准图像')
                ) : (
                  <div
                    className="relative inline-block cursor-crosshair"
                    style={{ width: `${zoom}%` }}
                    onPointerMove={handleImagePointerMove}
                    onPointerLeave={() => setHoverNorm(null)}
                  >
                    <img
                      src={baselineDataUri}
                      alt="基准图像"
                      onError={() => setBaseImgError(true)}
                      className="block w-full h-auto"
                    />
                    {renderBoxes(true)}
                    {renderCrosshairAndLoupe(baselineDataUri)}
                  </div>
                )}
              </div>
            </div>

            {/* Target Pane */}
            <div className="space-y-1.5 min-w-0">
              <div
                className={`px-2.5 py-1.5 text-[12px] font-medium flex items-center justify-between gap-2 rounded-[2px] ${
                  isDarkStage
                    ? 'bg-black/55 text-white/90 border border-white/10'
                    : 'bg-surface-0 text-ink-800 border border-border-subtle'
                }`}
              >
                <span className="truncate">目标 · {String(result.targetArtifact?.name || 'target')}</span>
                <span className="wb-mono wb-num opacity-75 shrink-0">
                  {targW || '?'}×{targH || '?'}
                </span>
              </div>
              <div
                ref={rightScrollRef}
                onScroll={() => handleSideScroll('right')}
                className="overflow-auto max-h-[600px] border border-white/10"
              >
                {targImgError ? (
                  renderBrokenFallback('目标图像')
                ) : (
                  <div
                    className="relative inline-block cursor-crosshair"
                    style={{ width: `${zoom}%` }}
                    onPointerMove={handleImagePointerMove}
                    onPointerLeave={() => setHoverNorm(null)}
                  >
                    <img
                      src={targetDataUri}
                      alt="目标图像"
                      onError={() => setTargImgError(true)}
                      className="block w-full h-auto"
                    />
                    {renderBoxes(true)}
                    {renderCrosshairAndLoupe(targetDataUri)}
                  </div>
                )}
              </div>
            </div>
          </div>
        ) : viewMode === 'overlay' ? (
          <div className="flex justify-center">
            {baseImgError || targImgError ? (
              renderBrokenFallback('叠加对比图像')
            ) : (
              <div
                className="relative inline-block shadow-md border border-white/15"
                style={{ width: `${zoom}%`, maxWidth: '100%' }}
                onPointerMove={handleImagePointerMove}
                onPointerLeave={() => setHoverNorm(null)}
              >
                <img
                  src={baselineDataUri}
                  alt="基准图像"
                  onError={() => setBaseImgError(true)}
                  className="block w-full h-auto"
                />
                <img
                  src={targetDataUri}
                  alt="目标图像叠加"
                  onError={() => setTargImgError(true)}
                  style={{ opacity: effectiveOverlayOpacity / 100 }}
                  className={`absolute inset-0 w-full h-full object-contain ${anchorClass} transition-opacity duration-75`}
                />
                {renderBoxes(true)}
              </div>
            )}
          </div>
        ) : viewMode === 'curtain' ? (
          <div className="flex justify-center">
            {baseImgError || targImgError ? (
              renderBrokenFallback('卷帘对比图像')
            ) : (
              <div
                ref={curtainContainerRef}
                onPointerDown={(e) => {
                  setDraggingCurtain(true);
                  e.currentTarget.setPointerCapture(e.pointerId);
                  updateCurtainFromPointer(e.clientX, e.clientY);
                }}
                onPointerMove={(e) => {
                  handleImagePointerMove(e);
                  if (!draggingCurtain) return;
                  updateCurtainFromPointer(e.clientX, e.clientY);
                }}
                onPointerUp={() => setDraggingCurtain(false)}
                onPointerCancel={() => setDraggingCurtain(false)}
                onPointerLeave={() => setHoverNorm(null)}
                className={`relative inline-block select-none shadow-md border border-white/15 ${
                  curtainOrientation === 'vertical' ? 'cursor-ns-resize' : 'cursor-ew-resize'
                }`}
                style={{ width: `${zoom}%`, maxWidth: '100%' }}
              >
                <img
                  src={targetDataUri}
                  alt="目标图像"
                  draggable={false}
                  onError={() => setTargImgError(true)}
                  className="block w-full h-auto"
                />
                <div
                  className="absolute inset-0 overflow-hidden pointer-events-none"
                  style={{
                    clipPath:
                      curtainOrientation === 'vertical'
                        ? `inset(0 0 ${100 - curtainPos}% 0)`
                        : `inset(0 ${100 - curtainPos}% 0 0)`,
                  }}
                >
                  <img
                    src={baselineDataUri}
                    alt="基准图像"
                    draggable={false}
                    onError={() => setBaseImgError(true)}
                    className={`block w-full h-full object-contain ${anchorClass}`}
                  />
                </div>
                {/* Corner Side Labels */}
                <span className="absolute top-2 left-2 px-2 py-0.5 bg-black/65 text-white text-[11px] wb-mono rounded-[2px] pointer-events-none">
                  基准
                </span>
                <span className="absolute bottom-2 right-2 px-2 py-0.5 bg-black/65 text-white text-[11px] wb-mono rounded-[2px] pointer-events-none">
                  目标
                </span>
                {/* Curtain Divider Handle */}
                {curtainOrientation === 'vertical' ? (
                  <div
                    style={{ top: `${curtainPos}%` }}
                    className="absolute left-0 right-0 h-0.5 bg-brand-500 pointer-events-none"
                  >
                    <div className="absolute left-1/2 -translate-x-1/2 -translate-y-1/2 px-2 py-0.5 bg-brand-600 text-white text-[11px] wb-mono rounded-[2px] shadow-xs">
                      ⇅
                    </div>
                  </div>
                ) : (
                  <div
                    style={{ left: `${curtainPos}%` }}
                    className="absolute top-0 bottom-0 w-0.5 bg-brand-500 pointer-events-none"
                  >
                    <div className="absolute top-1/2 -translate-y-1/2 -translate-x-1/2 px-1.5 py-0.5 bg-brand-600 text-white text-[11px] wb-mono rounded-[2px] shadow-xs">
                      ⇄
                    </div>
                  </div>
                )}
                {renderBoxes(false)}
              </div>
            )}
          </div>
        ) : viewMode === 'one-up' ? (
          <div className="flex justify-center">
            {baseImgError || targImgError ? (
              renderBrokenFallback('单图瞬切图像')
            ) : (
              <div
                className="relative inline-block shadow-md border border-white/15 cursor-pointer"
                style={{ width: `${zoom}%`, maxWidth: '100%' }}
                onClick={() => setOneUpSide((prev) => (prev === 'target' ? 'baseline' : 'target'))}
                onPointerMove={handleImagePointerMove}
                onPointerLeave={() => setHoverNorm(null)}
                title="点击或按住空格键切换基准 / 目标图像"
              >
                <img
                  src={activeOneUpSide === 'baseline' ? baselineDataUri : targetDataUri}
                  alt={activeOneUpSide === 'baseline' ? '基准图像' : '目标图像'}
                  onError={() =>
                    activeOneUpSide === 'baseline' ? setBaseImgError(true) : setTargImgError(true)
                  }
                  className="block w-full h-auto"
                />
                <span className="absolute top-2.5 left-2.5 px-2.5 py-1 bg-black/75 text-white text-[11.5px] wb-mono rounded-[2px] pointer-events-none">
                  {activeOneUpSide === 'baseline' ? 'A · 基准图像' : 'B · 目标图像'}
                  {spaceHeld ? '（按住空格预览中）' : ''}
                </span>
                {renderBoxes(true)}
              </div>
            )}
          </div>
        ) : (
          <div className="flex justify-center">
            {heatmapDataUri && !heatmapImgError ? (
              <div
                className="relative inline-block shadow-md border border-white/15"
                style={{ width: `${zoom}%`, maxWidth: '100%' }}
                onPointerMove={handleImagePointerMove}
                onPointerLeave={() => setHoverNorm(null)}
              >
                <img
                  src={heatmapDataUri}
                  alt="差异热力图"
                  onError={() => setHeatmapImgError(true)}
                  className="block w-full h-auto"
                />
                {renderBoxes(true)}
              </div>
            ) : (
              <div className="p-6 bg-surface-0 border border-border-subtle text-[12px] text-ink-500">
                当前图像未生成像素热力图或热力图无法预览
              </div>
            )}
          </div>
        )}
      </div>

      {/* Bottom Floating Spec & Telemetry Strip */}
      <div className="px-3.5 py-2 border-t border-border-subtle bg-surface-1 flex items-center justify-between flex-wrap gap-3 text-[12px] wb-mono wb-num text-ink-600">
        <div className="flex items-center gap-4 flex-wrap">
          <span>
            分辨率: <strong className="text-ink-900">{baseW || '?'}×{baseH || '?'}</strong>
            {' / '}
            <strong className={dimensionMismatch ? 'text-danger' : 'text-ink-900'}>
              {targW || '?'}×{targH || '?'}
            </strong>
          </span>
          <span>
            差异像素:{' '}
            <strong className={metrics.diffPixelRatio && metrics.diffPixelRatio > 0 ? 'text-danger' : 'text-success'}>
              {metrics.diffPixelRatio != null ? `${(metrics.diffPixelRatio * 100).toFixed(3)}%` : '未解码'}
            </strong>
          </span>
          <span>SSIM: <strong className="text-ink-900">{metrics.ssim != null ? metrics.ssim.toFixed(4) : 'N/A'}</strong></span>
          <span>PSNR: {metrics.psnrDb != null ? `${metrics.psnrDb} dB` : 'N/A'}</span>
          <span>dHash: {metrics.dhashDistance != null ? metrics.dhashDistance : 'N/A'}</span>
          <span>差异区: {metrics.diffRegionCount}</span>
        </div>
        <div className="flex items-center gap-3">
          {cursorPixelCoord && (
            <span className="px-1.5 py-0.5 bg-surface-0 border border-border-subtle rounded-[2px] text-brand-700 font-medium">
              X:{cursorPixelCoord.x} Y:{cursorPixelCoord.y}
            </span>
          )}
          <span className="text-ink-500">通道: {metrics.pixelBackend}</span>
        </div>
      </div>
    </div>
  );
};

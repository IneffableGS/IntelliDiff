import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  AlertTriangle,
  Columns2,
  Flame,
  ImageOff,
  Layers,
  Minus,
  Plus,
  RotateCcw,
  SplitSquareHorizontal,
} from 'lucide-react';
import type { UnifiedComparisonResult } from '../../types/unifiedCompare';
import { GlassRadioGroup, type GlassRadioOption } from '../GlassRadioGroup';

interface ImageDiffViewerProps {
  result: UnifiedComparisonResult;
  highlightBbox?: number[] | null;
  onSelectBbox?: (bbox: number[]) => void;
}

type ImageViewMode = 'side-by-side' | 'overlay' | 'curtain' | 'heatmap';

export const ImageDiffViewer: React.FC<ImageDiffViewerProps> = ({
  result,
  highlightBbox,
  onSelectBbox,
}) => {
  const payload = result.extensions.image?.payload;
  const [viewMode, setViewMode] = useState<ImageViewMode>('side-by-side');
  const [zoom, setZoom] = useState(100);
  const [overlayOpacity, setOverlayOpacity] = useState(50);
  const [curtainPos, setCurtainPos] = useState(50);
  const [showBoxes, setShowBoxes] = useState(true);
  const [syncScroll, setSyncScroll] = useState(true);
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
  }, [result.taskId]);

  useEffect(() => {
    if (viewMode === 'heatmap' && !payload?.heatmapDataUri) {
      setViewMode('side-by-side');
    }
  }, [viewMode, payload?.heatmapDataUri]);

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

  const updateCurtainFromClientX = useCallback((clientX: number) => {
    const rect = curtainContainerRef.current?.getBoundingClientRect();
    if (!rect || rect.width <= 0) return;
    const pct = Math.max(0, Math.min(100, ((clientX - rect.left) / rect.width) * 100));
    setCurtainPos(Math.round(pct));
  }, []);

  if (!payload) {
    return <div className="p-6 text-[13px] text-ink-500">缺少图像比对扩展数据</div>;
  }

  const baseW = Number(result.baselineArtifact?.width || 0);
  const baseH = Number(result.baselineArtifact?.height || 0);
  const targW = Number(result.targetArtifact?.width || 0);
  const targH = Number(result.targetArtifact?.height || 0);
  const dimensionMismatch = Boolean(baseW && baseH && targW && targH && (baseW !== targW || baseH !== targH));
  const { metrics, diffRegions, baselineDataUri, targetDataUri, heatmapDataUri, ocr } = payload;

  const modeOptions: GlassRadioOption<ImageViewMode>[] = [
    {
      value: 'side-by-side',
      label: (
        <span className="inline-flex items-center gap-1.5">
          <Columns2 className="w-3.5 h-3.5" />
          并排对比
        </span>
      ),
    },
    {
      value: 'overlay',
      label: (
        <span className="inline-flex items-center gap-1.5">
          <Layers className="w-3.5 h-3.5" />
          透明叠加
        </span>
      ),
    },
    {
      value: 'curtain',
      label: (
        <span className="inline-flex items-center gap-1.5">
          <SplitSquareHorizontal className="w-3.5 h-3.5" />
          卷帘对比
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
          差异热力图
        </span>
      ),
    },
  ];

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
                  ? 'border-brand-600 bg-brand-600/20 z-10'
                  : 'border-danger bg-danger/10 hover:bg-danger/20'
              }`}
            />
          );
        })}
      </div>
    );
  };

  const renderBrokenFallback = (label: string) => (
    <div className="p-8 bg-surface-1 border border-border-subtle text-center text-[12px] text-ink-500 flex flex-col items-center gap-2">
      <ImageOff className="w-5 h-5 text-ink-400" />
      <span>{label}加载失败或浏览器暂不支持该图像编码，上方指标与右侧差异面板仍可正常检视。</span>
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

  return (
    <div className="flex flex-col h-full bg-surface-0 rounded-none">
      {/* Top Toolbar — Parity with PDF Dual Viewer */}
      <div className="px-3.5 py-2 border-b border-border-subtle bg-surface-1 flex items-center justify-between flex-wrap gap-2.5">
        <GlassRadioGroup
          ariaLabel="图像对比视图模式"
          value={viewMode}
          options={modeOptions}
          onChange={setViewMode}
        />

        <div className="flex items-center gap-3 flex-wrap text-[12px]">
          {viewMode === 'side-by-side' && (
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
          )}

          <button
                type="button"
                role="switch"
                aria-checked={showBoxes}
                onClick={() => setShowBoxes((v) => !v)}
                className={`wb-switch ${showBoxes ? 'is-on' : ''}`}
              >
                <span className="wb-switch-knob" aria-hidden="true" />
                <span>高亮显示 ({diffRegions.length})</span>
              </button>

          {/* Zoom Controls (50%–200%, matching PDF cap) */}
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
              onClick={() => setZoom((z) => Math.min(200, z + 25))}
              disabled={zoom >= 200}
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

      {/* Metrics Strip */}
      <div className="px-3.5 py-1.5 border-b border-border-subtle bg-surface-0 flex items-center justify-between flex-wrap gap-3 text-[12px] wb-mono wb-num text-ink-600">
        <div className="flex items-center gap-4 flex-wrap">
          <span>
            尺寸: {baseW || '?'}×{baseH || '?'} / {targW || '?'}×{targH || '?'}
          </span>
          <span>
            像素差异率:{' '}
            <strong className={metrics.diffPixelRatio && metrics.diffPixelRatio > 0 ? 'text-danger' : 'text-success'}>
              {metrics.diffPixelRatio != null ? `${(metrics.diffPixelRatio * 100).toFixed(3)}%` : '未解码'}
            </strong>
          </span>
          <span>SSIM: {metrics.ssim != null ? metrics.ssim.toFixed(4) : 'N/A'}</span>
          <span>PSNR: {metrics.psnrDb != null ? `${metrics.psnrDb} dB` : 'N/A'}</span>
          <span>dHash 汉明距: {metrics.dhashDistance != null ? metrics.dhashDistance : 'N/A'}</span>
        </div>
        <span className="text-ink-500">解码通道: {metrics.pixelBackend}</span>
      </div>

      {/* Dimension Mismatch Warning */}
      {dimensionMismatch && (
        <div className="px-3.5 py-1.5 border-b border-danger-line bg-danger-soft/50 text-[12px] text-danger flex items-center gap-1.5">
          <AlertTriangle className="w-3.5 h-3.5 shrink-0" />
          <span>
            基准图像（{baseW}×{baseH}）与目标图像（{targW}×{targH}）分辨率不一致，叠加与卷帘视图按画布比例对齐展示，请重点核查尺寸与裁剪差异。
          </span>
        </div>
      )}

      {/* OCR Preview Banner if available */}
      {ocrSummaryText && (
        <div className="px-3.5 py-1.5 border-b border-border-subtle bg-surface-1 text-[12px] text-ink-700">
          {ocrSummaryText}
        </div>
      )}

      {/* Mode Controls (Overlay / Curtain Sliders) */}
      {viewMode === 'overlay' && (
        <div className="px-3.5 py-2 border-b border-border-subtle bg-surface-1 flex items-center gap-3 text-[12px] text-ink-700">
          <span>目标图透明度</span>
          <input
            type="range"
            min={0}
            max={100}
            value={overlayOpacity}
            onChange={(e) => setOverlayOpacity(Number(e.target.value))}
            className="w-56 accent-[#2563eb]"
          />
          <span className="wb-mono wb-num">{overlayOpacity}%</span>
        </div>
      )}
      {viewMode === 'curtain' && (
        <div className="px-3.5 py-2 border-b border-border-subtle bg-surface-1 flex items-center justify-between flex-wrap gap-3 text-[12px] text-ink-700">
          <div className="flex items-center gap-3">
            <span>卷帘分割位置（左：基准 / 右：目标）</span>
            <input
              type="range"
              min={0}
              max={100}
              value={curtainPos}
              onChange={(e) => setCurtainPos(Number(e.target.value))}
              className="w-56 accent-[#2563eb]"
            />
            <span className="wb-mono wb-num">{curtainPos}%</span>
          </div>
          <span className="text-ink-500">支持在画布上左右拖动分割线</span>
        </div>
      )}

      {/* Canvas Viewport */}
      <div ref={viewportRef} className="flex-1 overflow-auto bg-surface-2 p-4">
        {!baselineDataUri || !targetDataUri ? (
          <div className="p-8 bg-surface-0 border border-border-subtle rounded-none text-center text-[12px] text-ink-600">
            图像体积超过前端内联预览上限（4 MB）或格式不可直接在浏览器渲染，完整比对指标已在上方与右侧面板展示。
          </div>
        ) : viewMode === 'side-by-side' ? (
          <div className="grid grid-cols-1 xl:grid-cols-2 gap-4 items-start">
            <div className="bg-surface-0 border border-border-subtle rounded-none p-2.5">
              <div className="text-[12px] font-medium text-ink-800 mb-2 pb-1.5 border-b border-border-subtle flex items-center justify-between gap-2">
                <span className="truncate">基准图像 · {String(result.baselineArtifact?.name || 'baseline')}</span>
                <span className="wb-mono wb-num text-ink-500 shrink-0">
                  {baseW || '?'}×{baseH || '?'}
                </span>
              </div>
              <div
                ref={leftScrollRef}
                onScroll={() => handleSideScroll('left')}
                className="overflow-auto max-h-[560px]"
              >
                {baseImgError ? (
                  renderBrokenFallback('基准图像')
                ) : (
                  <div className="relative inline-block" style={{ width: `${zoom}%` }}>
                    <img
                      src={baselineDataUri}
                      alt="基准图像"
                      onError={() => setBaseImgError(true)}
                      className="block w-full h-auto"
                    />
                    {renderBoxes(true)}
                  </div>
                )}
              </div>
            </div>

            <div className="bg-surface-0 border border-border-subtle rounded-none p-2.5">
              <div className="text-[12px] font-medium text-ink-800 mb-2 pb-1.5 border-b border-border-subtle flex items-center justify-between gap-2">
                <span className="truncate">目标图像 · {String(result.targetArtifact?.name || 'target')}</span>
                <span className="wb-mono wb-num text-ink-500 shrink-0">
                  {targW || '?'}×{targH || '?'}
                </span>
              </div>
              <div
                ref={rightScrollRef}
                onScroll={() => handleSideScroll('right')}
                className="overflow-auto max-h-[560px]"
              >
                {targImgError ? (
                  renderBrokenFallback('目标图像')
                ) : (
                  <div className="relative inline-block" style={{ width: `${zoom}%` }}>
                    <img
                      src={targetDataUri}
                      alt="目标图像"
                      onError={() => setTargImgError(true)}
                      className="block w-full h-auto"
                    />
                    {renderBoxes(true)}
                  </div>
                )}
              </div>
            </div>
          </div>
        ) : viewMode === 'overlay' ? (
          <div className="bg-surface-0 border border-border-subtle p-3 flex justify-center">
            {baseImgError || targImgError ? (
              renderBrokenFallback('叠加对比图像')
            ) : (
              <div className="relative inline-block" style={{ width: `${zoom}%`, maxWidth: '100%' }}>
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
                  style={{ opacity: overlayOpacity / 100 }}
                  className="absolute inset-0 w-full h-full object-contain"
                />
                {renderBoxes(true)}
              </div>
            )}
          </div>
        ) : viewMode === 'curtain' ? (
          <div className="bg-surface-0 border border-border-subtle p-3 flex justify-center">
            {baseImgError || targImgError ? (
              renderBrokenFallback('卷帘对比图像')
            ) : (
              <div
                ref={curtainContainerRef}
                onPointerDown={(e) => {
                  setDraggingCurtain(true);
                  e.currentTarget.setPointerCapture(e.pointerId);
                  updateCurtainFromClientX(e.clientX);
                }}
                onPointerMove={(e) => {
                  if (!draggingCurtain) return;
                  updateCurtainFromClientX(e.clientX);
                }}
                onPointerUp={() => setDraggingCurtain(false)}
                onPointerCancel={() => setDraggingCurtain(false)}
                className="relative inline-block select-none cursor-ew-resize"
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
                  style={{ clipPath: `inset(0 ${100 - curtainPos}% 0 0)` }}
                >
                  <img
                    src={baselineDataUri}
                    alt="基准图像"
                    draggable={false}
                    onError={() => setBaseImgError(true)}
                    className="block w-full h-full object-contain"
                  />
                </div>
                <div
                  style={{ left: `${curtainPos}%` }}
                  className="absolute top-0 bottom-0 w-0.5 bg-brand-600 pointer-events-none"
                >
                  <div className="absolute top-1/2 -translate-y-1/2 -translate-x-1/2 px-1.5 py-0.5 bg-brand-600 text-white text-[12px] wb-mono rounded-[2px] shadow-xs">
                    ⇄
                  </div>
                </div>
                {renderBoxes(false)}
              </div>
            )}
          </div>
        ) : (
          <div className="bg-surface-0 border border-border-subtle p-3 flex justify-center">
            {heatmapDataUri && !heatmapImgError ? (
              <div className="relative inline-block" style={{ width: `${zoom}%`, maxWidth: '100%' }}>
                <img
                  src={heatmapDataUri}
                  alt="差异热力图"
                  onError={() => setHeatmapImgError(true)}
                  className="block w-full h-auto"
                />
                {renderBoxes(true)}
              </div>
            ) : (
              <div className="p-6 text-[12px] text-ink-500">当前图像未生成像素热力图或热力图无法预览</div>
            )}
          </div>
        )}
      </div>
    </div>
  );
};

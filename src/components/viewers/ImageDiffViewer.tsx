import React, { useState } from 'react';
import { Columns2, Layers, SplitSquareHorizontal, Flame, Minus, Plus, Square } from 'lucide-react';
import type { UnifiedComparisonResult } from '../../types/unifiedCompare';

interface ImageDiffViewerProps {
  result: UnifiedComparisonResult;
  highlightBbox?: number[] | null;
}

export const ImageDiffViewer: React.FC<ImageDiffViewerProps> = ({ result, highlightBbox }) => {
  const payload = result.extensions.image?.payload;
  const [viewMode, setViewMode] = useState<'side-by-side' | 'overlay' | 'curtain' | 'heatmap'>('side-by-side');
  const [zoom, setZoom] = useState(100);
  const [overlayOpacity, setOverlayOpacity] = useState(50);
  const [curtainPos, setCurtainPos] = useState(50);
  const [showBoxes, setShowBoxes] = useState(true);

  if (!payload) {
    return <div className="p-6 text-[13px] text-slate-500">缺少图像比对扩展数据</div>;
  }

  const baseW = Number(result.baselineArtifact?.width || 0);
  const baseH = Number(result.baselineArtifact?.height || 0);
  const targW = Number(result.targetArtifact?.width || 0);
  const targH = Number(result.targetArtifact?.height || 0);
  const { metrics, diffRegions, baselineDataUri, targetDataUri, heatmapDataUri } = payload;

  const renderBoxes = () => {
    if (!showBoxes || !diffRegions.length || !baseW || !baseH) return null;
    return (
      <div className="absolute inset-0 pointer-events-none">
        {diffRegions.map((reg, idx) => {
          const isFocused =
            highlightBbox &&
            highlightBbox.length === 4 &&
            Math.abs(highlightBbox[0] - reg.x) < 2 &&
            Math.abs(highlightBbox[1] - reg.y) < 2;
          return (
            <div
              key={idx}
              style={{
                left: `${(reg.x / baseW) * 100}%`,
                top: `${(reg.y / baseH) * 100}%`,
                width: `${(reg.width / baseW) * 100}%`,
                height: `${(reg.height / baseH) * 100}%`,
              }}
              className={`absolute border-2 ${
                isFocused ? 'border-[#2563eb] bg-[#2563eb]/15' : 'border-red-600 bg-red-500/10'
              }`}
            />
          );
        })}
      </div>
    );
  };

  return (
    <div className="flex flex-col h-full bg-white rounded-none">
      {/* Toolbar */}
      <div className="px-3.5 py-2 border-b border-slate-200 bg-slate-50 flex items-center justify-between flex-wrap gap-2">
        <div className="flex items-center gap-1">
          {(
            [
              ['side-by-side', '并排对比', Columns2],
              ['overlay', '透明叠加', Layers],
              ['curtain', '卷帘对比', SplitSquareHorizontal],
              ['heatmap', '差异热力图', Flame],
            ] as const
          ).map(([id, label, Icon]) => (
            <button
              key={id}
              type="button"
              onClick={() => setViewMode(id)}
              disabled={id === 'heatmap' && !heatmapDataUri}
              className={`inline-flex items-center gap-1.5 px-2.5 py-1 text-[12px] font-medium border rounded-[3px] transition-colors disabled:opacity-40 ${
                viewMode === id
                  ? 'bg-[#2563eb] text-white border-[#2563eb]'
                  : 'bg-white text-slate-700 border-slate-200 hover:bg-slate-100'
              }`}
            >
              <Icon className="w-3.5 h-3.5" />
              {label}
            </button>
          ))}
        </div>

        <div className="flex items-center gap-3 text-[12px]">
          <label className="inline-flex items-center gap-1.5 text-slate-700 cursor-pointer select-none">
            <input
              type="checkbox"
              checked={showBoxes}
              onChange={(e) => setShowBoxes(e.target.checked)}
              className="accent-[#2563eb]"
            />
            <Square className="w-3 h-3 text-red-600" />
            差异框 ({diffRegions.length})
          </label>
          <div className="flex items-center border border-slate-200 bg-white rounded-[3px] overflow-hidden">
            <button
              type="button"
              onClick={() => setZoom((z) => Math.max(25, z - 25))}
              className="p-1 hover:bg-slate-100"
              title="缩小"
            >
              <Minus className="w-3.5 h-3.5 text-slate-700" />
            </button>
            <span className="px-2 font-mono text-[12px] tabular-nums text-slate-700 border-x border-slate-200">
              {zoom}%
            </span>
            <button
              type="button"
              onClick={() => setZoom((z) => Math.min(300, z + 25))}
              className="p-1 hover:bg-slate-100"
              title="放大"
            >
              <Plus className="w-3.5 h-3.5 text-slate-700" />
            </button>
          </div>
        </div>
      </div>

      {/* Metrics Strip */}
      <div className="px-3.5 py-1.5 border-b border-slate-200 bg-white flex items-center justify-between flex-wrap gap-3 text-[12px] font-mono tabular-nums text-slate-600">
        <div className="flex items-center gap-4 flex-wrap">
          <span>尺寸: {baseW || '?'}×{baseH || '?'} / {targW || '?'}×{targH || '?'}</span>
          <span>像素差异率: {metrics.diffPixelRatio != null ? `${(metrics.diffPixelRatio * 100).toFixed(3)}%` : '未解码'}</span>
          <span>SSIM: {metrics.ssim != null ? metrics.ssim.toFixed(4) : 'N/A'}</span>
          <span>PSNR: {metrics.psnrDb != null ? `${metrics.psnrDb} dB` : 'N/A'}</span>
          <span>dHash 汉明距: {metrics.dhashDistance != null ? metrics.dhashDistance : 'N/A'}</span>
        </div>
        <span className="text-slate-500">解码通道: {metrics.pixelBackend}</span>
      </div>

      {/* Mode Controls (Overlay / Curtain Sliders) */}
      {viewMode === 'overlay' && (
        <div className="px-3.5 py-2 border-b border-slate-200 bg-slate-50 flex items-center gap-3 text-[12px] text-slate-700">
          <span>目标图透明度</span>
          <input
            type="range"
            min={0}
            max={100}
            value={overlayOpacity}
            onChange={(e) => setOverlayOpacity(Number(e.target.value))}
            className="w-56 accent-[#2563eb]"
          />
          <span className="font-mono tabular-nums">{overlayOpacity}%</span>
        </div>
      )}
      {viewMode === 'curtain' && (
        <div className="px-3.5 py-2 border-b border-slate-200 bg-slate-50 flex items-center gap-3 text-[12px] text-slate-700">
          <span>卷帘分割位置（左：基准 / 右：目标）</span>
          <input
            type="range"
            min={0}
            max={100}
            value={curtainPos}
            onChange={(e) => setCurtainPos(Number(e.target.value))}
            className="w-64 accent-[#2563eb]"
          />
          <span className="font-mono tabular-nums">{curtainPos}%</span>
        </div>
      )}

      {/* Canvas Viewport */}
      <div className="flex-1 overflow-auto bg-slate-100 p-4">
        {!baselineDataUri || !targetDataUri ? (
          <div className="p-8 bg-white border border-slate-200 rounded-[3px] text-center text-[12px] text-slate-600">
            图像体积超过前端内联预览上限（4 MB）或格式不可直接在浏览器渲染，完整比对指标已在上方与右侧面板展示。
          </div>
        ) : viewMode === 'side-by-side' ? (
          <div className="grid grid-cols-1 xl:grid-cols-2 gap-4 items-start">
            <div className="bg-white border border-slate-200 rounded-[3px] p-2">
              <div className="text-[12px] font-medium text-slate-600 mb-2 truncate">
                基准图像 · {String(result.baselineArtifact?.name || 'baseline')}
              </div>
              <div className="overflow-auto">
                <div className="relative inline-block" style={{ width: `${zoom}%` }}>
                  <img src={baselineDataUri} alt="基准图像" className="block w-full h-auto" />
                  {renderBoxes()}
                </div>
              </div>
            </div>
            <div className="bg-white border border-slate-200 rounded-[3px] p-2">
              <div className="text-[12px] font-medium text-slate-600 mb-2 truncate">
                目标图像 · {String(result.targetArtifact?.name || 'target')}
              </div>
              <div className="overflow-auto">
                <div className="relative inline-block" style={{ width: `${zoom}%` }}>
                  <img src={targetDataUri} alt="目标图像" className="block w-full h-auto" />
                  {renderBoxes()}
                </div>
              </div>
            </div>
          </div>
        ) : viewMode === 'overlay' ? (
          <div className="bg-white border border-slate-200 p-3 flex justify-center">
            <div className="relative inline-block" style={{ width: `${zoom}%`, maxWidth: '100%' }}>
              <img src={baselineDataUri} alt="基准图像" className="block w-full h-auto" />
              <img
                src={targetDataUri}
                alt="目标图像叠加"
                style={{ opacity: overlayOpacity / 100 }}
                className="absolute inset-0 w-full h-full object-contain"
              />
              {renderBoxes()}
            </div>
          </div>
        ) : viewMode === 'curtain' ? (
          <div className="bg-white border border-slate-200 p-3 flex justify-center">
            <div className="relative inline-block select-none" style={{ width: `${zoom}%`, maxWidth: '100%' }}>
              <img src={targetDataUri} alt="目标图像" className="block w-full h-auto" />
              <div
                className="absolute inset-0 overflow-hidden"
                style={{ clipPath: `inset(0 ${100 - curtainPos}% 0 0)` }}
              >
                <img src={baselineDataUri} alt="基准图像" className="block w-full h-full object-contain" />
              </div>
              <div
                style={{ left: `${curtainPos}%` }}
                className="absolute top-0 bottom-0 w-0.5 bg-[#2563eb] pointer-events-none"
              />
              {renderBoxes()}
            </div>
          </div>
        ) : (
          <div className="bg-white border border-slate-200 p-3 flex justify-center">
            {heatmapDataUri ? (
              <div className="relative inline-block" style={{ width: `${zoom}%`, maxWidth: '100%' }}>
                <img src={heatmapDataUri} alt="差异热力图" className="block w-full h-auto" />
                {renderBoxes()}
              </div>
            ) : (
              <div className="p-6 text-[12px] text-slate-500">当前图像未生成像素热力图</div>
            )}
          </div>
        )}
      </div>
    </div>
  );
};

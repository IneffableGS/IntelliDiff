import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle,
  ArrowLeftRight,
  ArrowRight,
  Ban,
  Check,
  ChevronDown,
  ChevronUp,
  ClipboardPaste,
  Code2,
  Copy,
  Download,
  History,
  Loader2,
  PanelRightClose,
  PanelRightOpen,
  Play,
  RefreshCw,
  RotateCcw,
  Search,
  Sparkles,
  Upload,
  X,
} from 'lucide-react';
import type {
  FormatDetectResponse,
  FormatFamily,
  UnifiedComparisonResult,
  UnifiedDifference,
  UnifiedReviewStatus,
  UnifiedTaskSummaryItem,
} from '../types/unifiedCompare';
import {
  cancelCompareTask,
  createCompareTask,
  detectCompareFiles,
  getCompareTask,
  listCompareTasks,
  reviewCompareDiff,
} from '../utils/compareApi';
import { StopCompareButton } from './StopCompareButton';
import {
  buildPastedFile,
  getTemplatesForFormat,
  loadComparePrefs,
  saveComparePrefs,
  supportsDirectPaste,
  type CompareWorkbenchPrefs,
  type PasteSubformat,
  type StructuredSubformat,
} from '../utils/compareWorkbenchPrefs';
import {
  buildUnifiedJsonScopePayload,
  findMatchingDiffForBbox,
  findMatchingDiffForLine,
  formatDurationMs,
  formatFileSize,
  getVerdictStyleTokens,
  validateCompareFile,
} from '../utils/multiFormatHelpers';
import { GlassRadioGroup, type GlassRadioOption } from './GlassRadioGroup';
import { useLiveNow } from '../hooks/useLiveNow';
import { computeTaskElapsedMs, formatTaskDuration } from '../utils/taskDuration';
import { TextDiffViewer } from './viewers/TextDiffViewer';
import { StructuredDataViewer } from './viewers/StructuredDataViewer';
import { ImageDiffViewer } from './viewers/ImageDiffViewer';
import { MarkdownDiffViewer } from './viewers/MarkdownDiffViewer';
import { CodeDiffViewer } from './viewers/CodeDiffViewer';
import { UnifiedDiffInspector } from './viewers/UnifiedDiffInspector';

export interface MultiFormatWorkbenchProps {
  initialFormat?: FormatFamily | 'auto';
  initialTaskId?: string | null;
  onClearInitialTaskId?: () => void;
  onSwitchToPdf?: (baselineFile?: File, targetFile?: File) => void;
  onResultChange?: (result: UnifiedComparisonResult | null) => void;
}

class ViewerErrorBoundary extends React.Component<
  { resetKey: string; children: React.ReactNode },
  { hasError: boolean; message: string }
> {
  constructor(props: { resetKey: string; children: React.ReactNode }) {
    super(props);
    this.state = { hasError: false, message: '' };
  }

  static getDerivedStateFromError(error: Error) {
    return { hasError: true, message: error?.message || '视图渲染异常' };
  }

  componentDidUpdate(prevProps: { resetKey: string }) {
    if (prevProps.resetKey !== this.props.resetKey && this.state.hasError) {
      this.setState({ hasError: false, message: '' });
    }
  }

  render() {
    if (this.state.hasError) {
      return (
        <div className="p-6 bg-surface-0 text-[13px] text-ink-700 space-y-3">
          <div className="flex items-center gap-2 text-danger font-medium">
            <AlertTriangle className="w-4 h-4 shrink-0" />
            <span>对比视图渲染发生异常：{this.state.message}</span>
          </div>
          <p className="text-[12px] text-ink-500">
            右侧差异检视面板与下方 JSON 协议结果仍可正常查看和导出。
          </p>
          <button
            type="button"
            onClick={() => this.setState({ hasError: false, message: '' })}
            className="wb-btn-secondary h-8 px-3 text-[12px]"
          >
            重试渲染视图
          </button>
        </div>
      );
    }
    return this.props.children;
  }
}

const FORMAT_META: Record<
  FormatFamily | 'auto',
  { label: string; accept: string; hint: string }
> = {
  auto: {
    label: '新建对比',
    accept:
      '.txt,.log,.text,.json,.xml,.yaml,.yml,.csv,.tsv,.png,.jpg,.jpeg,.bmp,.tif,.tiff,.webp,.md,.markdown,.py,.js,.jsx,.ts,.tsx,.java,.go,.rs,.c,.h,.cpp,.cc,.hpp,.sql,.html,.htm,.css,.sh,.bash,.pdf',
    hint: '支持文件上传与直接粘贴，自动识别格式、校验兼容性并切换对应专业查看器',
  },
  text: {
    label: '文本对比',
    accept: '.txt,.log,.text,.ini,.conf,.cfg,.env',
    hint: 'UTF-8 / GB18030 自动识别 · 支持文件上传或直接粘贴 · 行内词/字符级高亮与块移动',
  },
  structured_data: {
    label: '结构化数据对比',
    accept: '.json,.xml,.yaml,.yml,.csv,.tsv',
    hint: '统一覆盖 JSON / XML / YAML / CSV 语义节点与主键对账 · 严防 XXE / YAML 危险标签 / 前导零丢失',
  },
  image: {
    label: '图片对比',
    accept: '.png,.jpg,.jpeg,.bmp,.tif,.tiff,.webp',
    hint: '并排 / 叠加透明度 / 卷帘滑动 / 差异热力图 · SSIM / PSNR / dHash 量化指标 · 解压炸弹防护',
  },
  markdown: {
    label: 'Markdown 对比',
    accept: '.md,.markdown,.mdx',
    hint: '源码层 + CommonMark/GFM 结构层 + 沙箱零 XSS 渲染预览层三层协同对比',
  },
  code: {
    label: '代码对比',
    accept: '.py,.js,.jsx,.ts,.tsx,.java,.go,.rs,.c,.h,.cpp,.cc,.hpp,.sql,.html,.htm,.css,.sh,.bash',
    hint: '纯静态分析 · Python 原生 AST 语义对比 + JS/TS/Java/Go/Rust/C++/SQL 结构/Token 对比',
  },
  pdf: {
    label: 'PDF 对比',
    accept: '.pdf',
    hint: '上传双版 PDF 后可一键进入 PDF 专有高精工作台（含坐标高亮、表格与印章核验）',
  },
};

/* ---------- Minimal Zero-Dependency Valid PNG Generator for Offline Demo ---------- */
function crc32Bytes(buf: Uint8Array): number {
  let c = 0xffffffff;
  for (let i = 0; i < buf.length; i++) {
    c ^= buf[i];
    for (let k = 0; k < 8; k++) {
      c = (c >>> 1) ^ (0xedb88320 & -(c & 1));
    }
  }
  return (c ^ 0xffffffff) >>> 0;
}

function adler32Bytes(buf: Uint8Array): number {
  let a = 1;
  let b = 0;
  for (let i = 0; i < buf.length; i++) {
    a = (a + buf[i]) % 65521;
    b = (b + a) % 65521;
  }
  return ((b << 16) | a) >>> 0;
}

function makePngChunk(type: string, data: Uint8Array): Uint8Array {
  const out = new Uint8Array(12 + data.length);
  const view = new DataView(out.buffer);
  view.setUint32(0, data.length, false);
  for (let i = 0; i < 4; i++) out[4 + i] = type.charCodeAt(i);
  out.set(data, 8);
  const crc = crc32Bytes(out.subarray(4, 8 + data.length));
  view.setUint32(8 + data.length, crc, false);
  return out;
}

function createDemoPngFile(
  width: number,
  height: number,
  drawPixel: (x: number, y: number) => [number, number, number, number],
  fileName: string
): File {
  const raw = new Uint8Array(height * (1 + width * 4));
  let ptr = 0;
  for (let y = 0; y < height; y++) {
    raw[ptr++] = 0;
    for (let x = 0; x < width; x++) {
      const [r, g, b, a] = drawPixel(x, y);
      raw[ptr++] = r;
      raw[ptr++] = g;
      raw[ptr++] = b;
      raw[ptr++] = a;
    }
  }
  const blocks: Uint8Array[] = [new Uint8Array([0x78, 0x01])];
  const maxBlock = 65535;
  for (let offset = 0; offset < raw.length; offset += maxBlock) {
    const chunk = raw.subarray(offset, Math.min(raw.length, offset + maxBlock));
    const isFinal = offset + maxBlock >= raw.length ? 1 : 0;
    const hdr = new Uint8Array(5);
    hdr[0] = isFinal;
    hdr[1] = chunk.length & 0xff;
    hdr[2] = (chunk.length >>> 8) & 0xff;
    const nlen = ~chunk.length & 0xffff;
    hdr[3] = nlen & 0xff;
    hdr[4] = (nlen >>> 8) & 0xff;
    blocks.push(hdr, chunk);
  }
  const adlerBuf = new Uint8Array(4);
  new DataView(adlerBuf.buffer).setUint32(0, adler32Bytes(raw), false);
  blocks.push(adlerBuf);

  const idatLen = blocks.reduce((acc, b) => acc + b.length, 0);
  const idatData = new Uint8Array(idatLen);
  let idatPos = 0;
  for (const b of blocks) {
    idatData.set(b, idatPos);
    idatPos += b.length;
  }

  const ihdr = new Uint8Array(13);
  const ihdrView = new DataView(ihdr.buffer);
  ihdrView.setUint32(0, width, false);
  ihdrView.setUint32(4, height, false);
  ihdr[8] = 8;
  ihdr[9] = 6;
  ihdr[10] = 0;
  ihdr[11] = 0;
  ihdr[12] = 0;

  const sig = new Uint8Array([137, 80, 78, 71, 13, 10, 26, 10]);
  const c1 = makePngChunk('IHDR', ihdr);
  const c2 = makePngChunk('IDAT', idatData);
  const c3 = makePngChunk('IEND', new Uint8Array(0));
  const total = new Uint8Array(sig.length + c1.length + c2.length + c3.length);
  total.set(sig, 0);
  total.set(c1, sig.length);
  total.set(c2, sig.length + c1.length);
  total.set(c3, sig.length + c1.length + c2.length);
  return new File([total], fileName, { type: 'image/png' });
}

function buildDemoPair(
  format: FormatFamily | 'auto',
  structuredSub: StructuredSubformat
): { baseline: File; target: File; baselineText?: string; targetText?: string } {
  if (format === 'image') {
    const base = createDemoPngFile(
      140,
      90,
      (x, y) => {
        if (x < 4 || x >= 136 || y < 4 || y >= 86) return [37, 99, 235, 255];
        if (x >= 20 && x <= 62 && y >= 22 && y <= 66) return [15, 23, 42, 255];
        if (x >= 80 && x <= 122 && y >= 22 && y <= 66) return [226, 232, 240, 255];
        return [248, 250, 252, 255];
      },
      'baseline-card.png'
    );
    const target = createDemoPngFile(
      140,
      90,
      (x, y) => {
        if (x < 4 || x >= 136 || y < 4 || y >= 86) return [37, 99, 235, 255];
        if (x >= 20 && x <= 62 && y >= 22 && y <= 66) return [15, 23, 42, 255];
        if (x >= 80 && x <= 122 && y >= 22 && y <= 66) return [210, 4, 45, 255];
        return [248, 250, 252, 255];
      },
      'target-card.png'
    );
    return { baseline: base, target };
  }

  if (format === 'markdown') {
    const mdA = [
      '# IntelliDiff 契约条款变更说明',
      '',
      '## 1. 保障范围',
      '本产品提供 **身故保障** 与 *意外医疗* 双重责任。',
      '',
      '| 项目 | 等待期 | 保额上限 |',
      '| --- | --- | --- |',
      '| 主险身故 | 90 天 | 500,000 元 |',
      '| 意外医疗 | 0 天 | 50,000 元 |',
      '',
      '- [x] 已完成条文初审',
      '- [ ] 待法务复核',
      '',
      '参考链接：[条款详情](https://example.com/policy-v1)',
    ].join('\n');
    const mdB = [
      '# IntelliDiff 契约条款变更说明',
      '',
      '## 1. 保障范围',
      '本产品提供 **身故保障** 与 _意外医疗_ 双重责任，并新增住院津贴。',
      '',
      '| 项目 | 等待期 | 保额上限 |',
      '| --- | --- | --- |',
      '| 主险身故 | 180 天 | 500,000 元 |',
      '| 意外医疗 | 0 天 | 80,000 元 |',
      '',
      '- [x] 已完成条文初审',
      '- [x] 待法务复核',
      '',
      '参考链接：[条款详情](https://example.com/policy-v2)',
    ].join('\n');
    return {
      baseline: new File([mdA], 'policy-guide-v1.md', { type: 'text/markdown' }),
      target: new File([mdB], 'policy-guide-v2.md', { type: 'text/markdown' }),
      baselineText: mdA,
      targetText: mdB,
    };
  }

  if (format === 'code') {
    const pyA = [
      'import decimal',
      '',
      'def calculate_premium(base_amount: float, age: int, discount: float = 0.0) -> float:',
      '    """Calculate annual policy premium."""',
      '    if age < 18:',
      '        rate = 0.85',
      '    else:',
      '        rate = 1.00',
      '    return round(base_amount * rate * (1.0 - discount), 2)',
    ].join('\n');
    const pyB = [
      'import decimal',
      'import logging',
      '',
      'def calculate_premium(base_amount: float, age: int, discount: float = 0.05, vip: bool = False) -> float:',
      '    """Calculate annual policy premium with VIP support."""',
      '    if age < 18:',
      '        rate = 0.80',
      '    elif vip:',
      '        rate = 0.90',
      '    else:',
      '        rate = 1.00',
      '    return round(base_amount * rate * (1.0 - discount), 2)',
    ].join('\n');
    return {
      baseline: new File([pyA], 'premium_calc_v1.py', { type: 'text/x-python' }),
      target: new File([pyB], 'premium_calc_v2.py', { type: 'text/x-python' }),
      baselineText: pyA,
      targetText: pyB,
    };
  }

  if (format === 'structured_data') {
    if (structuredSub === 'csv') {
      const csvA = [
        'policy_code,plan_name,waiting_days,annual_premium',
        '001024,瑞享终身寿险,90,12800.00',
        '001025,瑞安重疾险,180,6400.50',
        '001026,意外伤害医疗,0,580.00',
      ].join('\n');
      const csvB = [
        'policy_code,plan_name,waiting_days,annual_premium',
        '001024,瑞享终身寿险,90,13200.00',
        '001025,瑞安重疾险（升级版）,90,6400.50',
        '001027,住院津贴附加险,30,420.00',
      ].join('\n');
      return {
        baseline: new File([csvA], 'rates-v1.csv', { type: 'text/csv' }),
        target: new File([csvB], 'rates-v2.csv', { type: 'text/csv' }),
        baselineText: csvA,
        targetText: csvB,
      };
    }
    if (structuredSub === 'xml') {
      const xmlA = `<?xml version="1.0" encoding="UTF-8"?>\n<policy version="1.0">\n  <holder>张三</holder>\n  <premium currency="CNY">12800.00</premium>\n  <waitingDays>90</waitingDays>\n</policy>\n`;
      const xmlB = `<?xml version="1.0" encoding="UTF-8"?>\n<policy version="1.1">\n  <holder>张三</holder>\n  <premium currency="CNY">13500.00</premium>\n  <waitingDays>180</waitingDays>\n  <rider>意外医疗</rider>\n</policy>\n`;
      return {
        baseline: new File([xmlA], 'policy-v1.xml', { type: 'application/xml' }),
        target: new File([xmlB], 'policy-v2.xml', { type: 'application/xml' }),
        baselineText: xmlA,
        targetText: xmlB,
      };
    }
    if (structuredSub === 'yaml') {
      const yamlA = `service: intellidiff-compare\nversion: "2.0"\nlimits:\n  max_pages: 120\n  timeout_sec: 30\nfeatures:\n  - pdf\n  - json\n`;
      const yamlB = `service: intellidiff-compare\nversion: "3.0"\nlimits:\n  max_pages: 200\n  timeout_sec: 45\nfeatures:\n  - pdf\n  - json\n  - markdown\n`;
      return {
        baseline: new File([yamlA], 'config-v1.yaml', { type: 'application/x-yaml' }),
        target: new File([yamlB], 'config-v2.yaml', { type: 'application/x-yaml' }),
        baselineText: yamlA,
        targetText: yamlB,
      };
    }
    const jsonA = JSON.stringify(
      {
        productCode: 'RUI-2026-01',
        waitingDays: 90,
        premium: 12800.0,
        gracePeriodNote: null,
        riders: [
          { code: 'R01', name: '附加意外医疗', limit: 50000 },
          { code: 'R02', name: '附加豁免保费', limit: 100000 },
        ],
      },
      null,
      2
    );
    const jsonB = JSON.stringify(
      {
        productCode: 'RUI-2026-01',
        waitingDays: 180,
        premium: '12800.0',
        gracePeriodNote: '',
        riders: [
          { code: 'R01', name: '附加意外医疗', limit: 80000 },
          { code: 'R03', name: '附加住院津贴', limit: 30000 },
        ],
      },
      null,
      2
    );
    return {
      baseline: new File([jsonA], 'product-v1.json', { type: 'application/json' }),
      target: new File([jsonB], 'product-v2.json', { type: 'application/json' }),
      baselineText: jsonA,
      targetText: jsonB,
    };
  }

  const txtA = [
    '第一条 合同构成',
    '本保险合同由保险单、条款、投保单及批单组成。',
    '第二条 等待期约定',
    '自本合同生效之日起 90 日内为等待期。',
    '第三条 宽限期',
    '分期支付保险费的，宽限期为 60 日。',
    '第四条 争议处理',
    '因履行本合同发生的争议，由双方协商解决。',
  ].join('\n');
  const txtB = [
    '第一条 合同构成',
    '本保险合同由电子保险单、条款、投保单及批单组成。',
    '第三条 宽限期',
    '分期支付保险费的，宽限期为 60 日。',
    '第二条 等待期约定',
    '自本合同生效之日起 180 日内为等待期。',
    '第四条 争议处理',
    '因履行本合同发生的争议，由双方协商或依法向人民法院起诉解决。',
  ].join('\n');
  return {
    baseline: new File([txtA], 'clause-baseline.txt', { type: 'text/plain' }),
    target: new File([txtB], 'clause-target.txt', { type: 'text/plain' }),
    baselineText: txtA,
    targetText: txtB,
  };
}

type JsonScope = 'full' | 'summary' | 'differences' | 'coverage';

export const MultiFormatWorkbench: React.FC<MultiFormatWorkbenchProps> = ({
  initialFormat = 'auto',
  initialTaskId = null,
  onClearInitialTaskId,
  onSwitchToPdf,
  onResultChange,
}) => {
  const isLockedFormat = initialFormat !== 'auto';
  const [formatOverride, setFormatOverride] = useState<FormatFamily | 'auto'>(initialFormat);
  const [inputMode, setInputMode] = useState<'file' | 'paste'>('file');
  const [autoPasteKind, setAutoPasteKind] = useState<PasteSubformat>('txt');

  // File mode inputs
  const [baselineFile, setBaselineFile] = useState<File | null>(null);
  const [targetFile, setTargetFile] = useState<File | null>(null);
  // Direct paste mode inputs
  const [baselineText, setBaselineText] = useState('');
  const [targetText, setTargetText] = useState('');

  const [detection, setDetection] = useState<FormatDetectResponse | null>(null);
  const [detecting, setDetecting] = useState(false);
  const [running, setRunning] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const [activeTaskId, setActiveTaskId] = useState<string | null>(null);
  const [cancelledNotice, setCancelledNotice] = useState<string | null>(null);
  const [runStartedAtIso, setRunStartedAtIso] = useState<string | null>(null);
  const liveRunNowMs = useLiveNow(running, 1000);
  const liveRunElapsedLabel = useMemo(() => {
    if (!running || !runStartedAtIso) return null;
    const ms = computeTaskElapsedMs({
      status: 'running',
      startedAt: runStartedAtIso,
      nowMs: liveRunNowMs,
    });
    return ms != null ? formatTaskDuration(ms, { live: true }) : null;
  }, [running, runStartedAtIso, liveRunNowMs]);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [result, setResult] = useState<UnifiedComparisonResult | null>(null);
  const [selectedDiff, setSelectedDiff] = useState<UnifiedDifference | null>(null);
  const [dragTarget, setDragTarget] = useState<'baseline' | 'target' | null>(null);
  const [uploadExpanded, setUploadExpanded] = useState(true);
  // On-demand right-hand diff review drawer (default closed so specialized viewers own 100% width)
  const [inspectorOpen, setInspectorOpen] = useState(false);

  // Persisted format-specific preferences (Parameter Memory)
  const [prefs, setPrefs] = useState<CompareWorkbenchPrefs>(loadComparePrefs);

  // Recent tasks drawer
  const [showRecent, setShowRecent] = useState(false);
  const [recentTasks, setRecentTasks] = useState<UnifiedTaskSummaryItem[]>([]);
  const [loadingRecent, setLoadingRecent] = useState(false);

  // Default-collapsed JSON observability panel (parity with ComparisonJsonPanel)
  const [jsonExpanded, setJsonExpanded] = useState(false);
  const [jsonScope, setJsonScope] = useState<JsonScope>('full');
  const [jsonSearch, setJsonSearch] = useState('');
  const [copiedJson, setCopiedJson] = useState(false);

  const baseInputRef = useRef<HTMLInputElement | null>(null);
  const targetInputRef = useRef<HTMLInputElement | null>(null);
  const workspaceSectionRef = useRef<HTMLElement | null>(null);
  const compareSeqRef = useRef(0);
  const activeTaskIdRef = useRef<string | null>(null);
  const abortControllerRef = useRef<AbortController | null>(null);
  const pollTimerRef = useRef<number | null>(null);
  const cancelRequestedForSeqRef = useRef<number | null>(null);
  const prevInitialFormatRef = useRef<FormatFamily | 'auto'>(initialFormat);

  const clearActivePoll = useCallback(() => {
    if (pollTimerRef.current !== null) {
      window.clearTimeout(pollTimerRef.current);
      pollTimerRef.current = null;
    }
    if (abortControllerRef.current) {
      abortControllerRef.current.abort();
      abortControllerRef.current = null;
    }
  }, []);

  // Best-effort backend cancel if user navigates away mid-run
  useEffect(() => {
    return () => {
      clearActivePoll();
      const tid = activeTaskIdRef.current;
      if (tid) {
        activeTaskIdRef.current = null;
        void cancelCompareTask(tid).catch(() => undefined);
      }
    };
  }, [clearActivePoll]);

  const updatePref = useCallback(
    <K extends keyof CompareWorkbenchPrefs>(key: K, value: CompareWorkbenchPrefs[K]) => {
      setPrefs((prev) => {
        const next = { ...prev, [key]: value };
        saveComparePrefs(next);
        return next;
      });
    },
    []
  );

  const applyPrefsPatch = useCallback(
    (updater: (prev: CompareWorkbenchPrefs) => CompareWorkbenchPrefs) => {
      setPrefs((prev) => {
        const next = updater(prev);
        saveComparePrefs(next);
        return next;
      });
    },
    []
  );

  // Reset stale format-incompatible inputs/results when navigating between format workspaces
  useEffect(() => {
    const changed = prevInitialFormatRef.current !== initialFormat;
    prevInitialFormatRef.current = initialFormat;
    setFormatOverride(initialFormat);
    setErrorMsg(null);
    if (!supportsDirectPaste(initialFormat)) {
      setInputMode('file');
    }
    if (changed) {
      compareSeqRef.current += 1;
      clearActivePoll();
      if (activeTaskIdRef.current) {
        const orphanId = activeTaskIdRef.current;
        activeTaskIdRef.current = null;
        void cancelCompareTask(orphanId).catch(() => undefined);
      }
      setActiveTaskId(null);
      setRunning(false);
      setCancelling(false);
      setCancelledNotice(null);
      setBaselineFile(null);
      setTargetFile(null);
      setBaselineText('');
      setTargetText('');
      setDetection(null);
      setResult(null);
      setSelectedDiff(null);
      setUploadExpanded(true);
      setInspectorOpen(false);
      setJsonExpanded(false);
    }
  }, [initialFormat, clearActivePoll]);

  useEffect(() => {
    onResultChange?.(result);
  }, [result, onResultChange]);

  const effectiveFormat: FormatFamily | 'auto' = useMemo(() => {
    if (formatOverride !== 'auto') return formatOverride;
    if (inputMode === 'paste') {
      if (['json', 'xml', 'yaml', 'csv'].includes(autoPasteKind)) return 'structured_data';
      if (autoPasteKind === 'md') return 'markdown';
      if (autoPasteKind === 'code') return 'code';
      return 'text';
    }
    if (detection?.compatible && detection.baseline?.formatFamily) {
      return detection.baseline.formatFamily as FormatFamily;
    }
    return 'auto';
  }, [formatOverride, inputMode, autoPasteKind, detection]);

  const canPasteHere = supportsDirectPaste(formatOverride);
  const templates = useMemo(() => getTemplatesForFormat(effectiveFormat), [effectiveFormat]);

  const handleSelectFile = useCallback(
    (side: 'baseline' | 'target', file: File | null) => {
      if (!file) return;
      const err = validateCompareFile(file, formatOverride);
      if (err) {
        setErrorMsg(err);
        return;
      }
      setErrorMsg(null);
      if (side === 'baseline') {
        setBaselineFile(file);
      } else {
        setTargetFile(file);
      }
    },
    [formatOverride]
  );

  // Run backend format detection whenever both files or override change (in file mode)
  useEffect(() => {
    if (inputMode !== 'file' || !baselineFile || !targetFile) {
      setDetection(null);
      return;
    }
    let cancelled = false;
    setDetecting(true);
    setErrorMsg(null);
    void detectCompareFiles(baselineFile, targetFile, formatOverride)
      .then((res) => {
        if (!cancelled) setDetection(res);
      })
      .catch((err) => {
        if (!cancelled) {
          setDetection(null);
          setErrorMsg(err instanceof Error ? err.message : '格式探测失败');
        }
      })
      .finally(() => {
        if (!cancelled) setDetecting(false);
      });
    return () => {
      cancelled = true;
    };
  }, [inputMode, baselineFile, targetFile, formatOverride]);

  const handleLoadHistoricalTask = useCallback(async (taskId: string) => {
    const seq = ++compareSeqRef.current;
    clearActivePoll();
    activeTaskIdRef.current = null;
    setActiveTaskId(null);
    setCancelling(false);
    setCancelledNotice(null);
    setRunning(true);
    setRunStartedAtIso(new Date().toISOString());
    setErrorMsg(null);
    try {
      const loaded = await getCompareTask(taskId);
      if (seq !== compareSeqRef.current) return;
      if (loaded.status === 'cancelled') {
        setResult(null);
        setSelectedDiff(null);
        setUploadExpanded(true);
        setShowRecent(false);
        setCancelledNotice(
          `历史对比任务 ${loaded.taskId} 已处于「已取消」终态，未生成有效比对结果。`
        );
        return;
      }
      if (loaded.status === 'queued' || loaded.status === 'running') {
        activeTaskIdRef.current = loaded.taskId;
        setActiveTaskId(loaded.taskId);
        if (loaded.createdAt) setRunStartedAtIso(loaded.createdAt);
        setShowRecent(false);
        const controller = new AbortController();
        abortControllerRef.current = controller;
        const pollHistorical = async (attempt: number) => {
          if (seq !== compareSeqRef.current) return;
          try {
            const current = await getCompareTask(loaded.taskId, controller.signal);
            if (seq !== compareSeqRef.current) return;
            if (current.status === 'queued' || current.status === 'running') {
              pollTimerRef.current = window.setTimeout(
                () => void pollHistorical(attempt + 1),
                attempt < 5 ? 450 : 900
              );
              return;
            }
            activeTaskIdRef.current = null;
            setActiveTaskId(null);
            setRunning(false);
            if (current.status === 'cancelled') {
              setCancelledNotice(`比对任务 ${current.taskId} 已停止（状态：已取消）。`);
              return;
            }
            if (current.status === 'failed') {
              setErrorMsg(current.errorMessage || current.statement || '比对任务执行失败');
              return;
            }
            setResult(current);
            setSelectedDiff(current.differences[0] ?? null);
            setUploadExpanded(false);
          } catch (err) {
            if (seq !== compareSeqRef.current) return;
            if (err instanceof DOMException && err.name === 'AbortError') return;
            activeTaskIdRef.current = null;
            setActiveTaskId(null);
            setRunning(false);
            setErrorMsg(err instanceof Error ? err.message : '轮询任务状态失败');
          }
        };
        pollTimerRef.current = window.setTimeout(() => void pollHistorical(0), 400);
        return;
      }
      setResult(loaded);
      setSelectedDiff(loaded.differences[0] ?? null);
      setUploadExpanded(false);
      setShowRecent(false);
      setRunning(false);
    } catch (err) {
      if (seq !== compareSeqRef.current) return;
      setErrorMsg(err instanceof Error ? err.message : '加载历史对比任务失败');
      setRunning(false);
    }
  }, [clearActivePoll]);

  // Restore task when navigated from Task Center
  useEffect(() => {
    if (!initialTaskId) return;
    void handleLoadHistoricalTask(initialTaskId);
    onClearInitialTaskId?.();
  }, [initialTaskId, handleLoadHistoricalTask, onClearInitialTaskId]);

  const buildOptionsPayload = useCallback(
    (fmt: FormatFamily | 'auto'): Record<string, unknown> => {
      if (fmt === 'text') {
        return {
          compareMode: prefs.textMode,
          ignoreWhitespace: prefs.ignoreWhitespace,
          ignoreBlankLines: prefs.ignoreBlankLines,
          ignoreCase: prefs.ignoreCase,
          inlineGranularity: prefs.inlineGranularity,
        };
      }
      if (fmt === 'structured_data') {
        const pk = prefs.csvPrimaryKey
          .split(',')
          .map((s) => s.trim())
          .filter(Boolean);
        return {
          ignoreKeyOrder: prefs.ignoreKeyOrder,
          arrayMatchMode: prefs.arrayMatchMode,
          arrayKeyField: prefs.arrayKeyField.trim() || undefined,
          primaryKey: pk.length > 0 ? pk : undefined,
          ignoreComments: prefs.xmlIgnoreComments,
        };
      }
      if (fmt === 'image') {
        return {
          compareMode: prefs.imageMode,
          pixelThreshold: prefs.pixelThreshold,
          ignoreAlpha: prefs.ignoreAlpha,
        };
      }
      if (fmt === 'markdown') {
        return {
          compareMode: prefs.mdMode,
          ignoreFormattingOnly: prefs.mdIgnoreFormattingOnly,
        };
      }
      if (fmt === 'code') {
        return {
          compareMode: prefs.codeMode,
          language: prefs.codeLang === 'auto' ? undefined : prefs.codeLang,
        };
      }
      return {};
    },
    [prefs]
  );

  const handleStopCompare = useCallback(async () => {
    if (!running || cancelling) return;
    const seq = compareSeqRef.current;
    cancelRequestedForSeqRef.current = seq;
    setCancelling(true);
    setErrorMsg(null);

    const taskId = activeTaskIdRef.current;
    if (!taskId) {
      // Submission request is still in-flight before taskId returned: abort HTTP and fence late return
      clearActivePoll();
      compareSeqRef.current += 1;
      setRunning(false);
      setCancelling(false);
      setCancelledNotice('已停止正在提交的对比任务；如后端已受理，将自动补发取消信号。');
      return;
    }

    clearActivePoll();
    try {
      const resp = await cancelCompareTask(taskId);
      if (seq !== compareSeqRef.current) return;
      activeTaskIdRef.current = null;
      setActiveTaskId(null);
      setRunning(false);
      setCancelling(false);
      const serverTask = resp.task;
      if (serverTask && serverTask.status === 'succeeded') {
        // Task finished milliseconds before cancel arrived — report honest completed state
        setResult(serverTask);
        setSelectedDiff(serverTask.differences[0] ?? null);
        setUploadExpanded(false);
        setCancelledNotice(null);
        return;
      }
      const extNote =
        typeof resp.leaseCancel?.externalCancelNote === 'string' && resp.leaseCancel.externalCancelNote
          ? ` ${resp.leaseCancel.externalCancelNote}`
          : '';
      setCancelledNotice(
        `比对任务 ${taskId} 已停止（状态：已取消），后端计算资源已释放，未写入最终比对结论。${extNote}`
      );
    } catch (err) {
      if (seq !== compareSeqRef.current) return;
      setCancelling(false);
      setErrorMsg(err instanceof Error ? err.message : '停止对比任务失败，请重试');
      // Resume polling so UI stays consistent with backend state if cancel was rejected (e.g. 403/network)
      const resumeController = new AbortController();
      abortControllerRef.current = resumeController;
      const resumePoll = async () => {
        if (seq !== compareSeqRef.current || !activeTaskIdRef.current) return;
        try {
          const cur = await getCompareTask(taskId, resumeController.signal);
          if (seq !== compareSeqRef.current) return;
          if (cur.status === 'queued' || cur.status === 'running') {
            pollTimerRef.current = window.setTimeout(() => void resumePoll(), 800);
            return;
          }
          activeTaskIdRef.current = null;
          setActiveTaskId(null);
          setRunning(false);
          if (cur.status === 'succeeded') {
            setResult(cur);
            setSelectedDiff(cur.differences[0] ?? null);
            setUploadExpanded(false);
          } else if (cur.status === 'cancelled') {
            setCancelledNotice(`比对任务 ${taskId} 已停止（状态：已取消）。`);
          } else {
            setErrorMsg(cur.errorMessage || cur.statement || '比对任务执行失败');
          }
        } catch {
          if (seq === compareSeqRef.current) {
            setRunning(false);
          }
        }
      };
      pollTimerRef.current = window.setTimeout(() => void resumePoll(), 500);
    }
  }, [running, cancelling, clearActivePoll]);

  const runCompareWithFiles = useCallback(
    async (
      base: File,
      targ: File,
      override: FormatFamily | 'auto',
      optsFormat: FormatFamily | 'auto'
    ) => {
      const seq = ++compareSeqRef.current;
      cancelRequestedForSeqRef.current = null;
      clearActivePoll();
      activeTaskIdRef.current = null;
      setActiveTaskId(null);
      setCancelling(false);
      setCancelledNotice(null);
      setRunning(true);
      setRunStartedAtIso(new Date().toISOString());
      setErrorMsg(null);
      setSelectedDiff(null);

      const controller = new AbortController();
      abortControllerRef.current = controller;

      try {
        const created = await createCompareTask({
          baselineFile: base,
          targetFile: targ,
          formatOverride: override,
          options: buildOptionsPayload(optsFormat),
          async: true,
          signal: controller.signal,
        });

        // If user clicked Stop while POST was in-flight, cancel the newly created backend task immediately
        if (seq !== compareSeqRef.current || cancelRequestedForSeqRef.current === seq) {
          if (created.taskId && (created.status === 'queued' || created.status === 'running')) {
            void cancelCompareTask(created.taskId).catch(() => undefined);
          }
          return;
        }

        if (created.createdAt) {
          setRunStartedAtIso(created.createdAt);
        }

        if (created.status === 'queued' || created.status === 'running') {
          activeTaskIdRef.current = created.taskId;
          setActiveTaskId(created.taskId);

          const pollStatus = async (attempt: number) => {
            if (seq !== compareSeqRef.current || cancelRequestedForSeqRef.current === seq) return;
            try {
              const current = await getCompareTask(created.taskId, controller.signal);
              if (seq !== compareSeqRef.current || cancelRequestedForSeqRef.current === seq) return;
              if (current.status === 'queued' || current.status === 'running') {
                pollTimerRef.current = window.setTimeout(
                  () => void pollStatus(attempt + 1),
                  attempt < 6 ? 350 : 800
                );
                return;
              }
              activeTaskIdRef.current = null;
              setActiveTaskId(null);
              setRunning(false);
              if (current.status === 'cancelled') {
                setCancelledNotice(
                  `比对任务 ${current.taskId} 已停止（状态：已取消），未写入最终比对结论。`
                );
                return;
              }
              if (current.status === 'failed') {
                setErrorMsg(current.errorMessage || current.statement || '执行比对失败');
                return;
              }
              setResult(current);
              setSelectedDiff(current.differences[0] ?? null);
              setUploadExpanded(false);
            } catch (err) {
              if (seq !== compareSeqRef.current || cancelRequestedForSeqRef.current === seq) return;
              if (err instanceof DOMException && err.name === 'AbortError') return;
              activeTaskIdRef.current = null;
              setActiveTaskId(null);
              setRunning(false);
              setErrorMsg(err instanceof Error ? err.message : '获取比对任务状态失败');
            }
          };

          pollTimerRef.current = window.setTimeout(() => void pollStatus(0), 220);
          return;
        }

        // Already settled synchronously
        setRunning(false);
        if (created.status === 'cancelled') {
          setCancelledNotice(`比对任务 ${created.taskId} 已停止（状态：已取消）。`);
          return;
        }
        if (created.status === 'failed') {
          setErrorMsg(created.errorMessage || created.statement || '执行比对失败');
          return;
        }
        setResult(created);
        setSelectedDiff(created.differences[0] ?? null);
        setUploadExpanded(false);
      } catch (err) {
        if (seq !== compareSeqRef.current || cancelRequestedForSeqRef.current === seq) return;
        if (err instanceof DOMException && err.name === 'AbortError') return;
        activeTaskIdRef.current = null;
        setActiveTaskId(null);
        setRunning(false);
        setErrorMsg(err instanceof Error ? err.message : '执行比对失败');
      }
    },
    [buildOptionsPayload, clearActivePoll]
  );

  const handleRunCompare = useCallback(async () => {
    if (inputMode === 'paste') {
      if (!baselineText.trim() && !targetText.trim()) {
        setErrorMsg('请先在基准和目标输入框中粘贴或输入待对比内容');
        return;
      }
      const bBuilt = buildPastedFile({
        content: baselineText,
        side: 'baseline',
        format: formatOverride,
        structuredSub: prefs.structuredSub,
        codeLang: prefs.codeLang,
        autoPasteKind,
      });
      const tBuilt = buildPastedFile({
        content: targetText,
        side: 'target',
        format: formatOverride,
        structuredSub: prefs.structuredSub,
        codeLang: prefs.codeLang,
        autoPasteKind,
      });
      await runCompareWithFiles(
        bBuilt.file,
        tBuilt.file,
        bBuilt.resolvedFormat,
        bBuilt.resolvedFormat
      );
      return;
    }

    if (!baselineFile || !targetFile) return;
    if (effectiveFormat === 'pdf' && onSwitchToPdf) {
      onSwitchToPdf(baselineFile, targetFile);
      return;
    }
    await runCompareWithFiles(baselineFile, targetFile, formatOverride, effectiveFormat);
  }, [
    inputMode,
    baselineText,
    targetText,
    formatOverride,
    prefs.structuredSub,
    prefs.codeLang,
    autoPasteKind,
    baselineFile,
    targetFile,
    effectiveFormat,
    onSwitchToPdf,
    runCompareWithFiles,
  ]);

  const handleSwapSides = () => {
    if (inputMode === 'paste') {
      setBaselineText(targetText);
      setTargetText(baselineText);
    } else {
      setBaselineFile(targetFile);
      setTargetFile(baselineFile);
    }
  };

  const handleLoadDemo = async () => {
    const targetFmt = effectiveFormat === 'auto' ? 'text' : effectiveFormat;
    if (targetFmt === 'pdf') return;
    const pair = buildDemoPair(targetFmt, prefs.structuredSub);
    if (inputMode === 'paste' && pair.baselineText != null && pair.targetText != null) {
      setBaselineText(pair.baselineText);
      setTargetText(pair.targetText);
    } else {
      setBaselineFile(pair.baseline);
      setTargetFile(pair.target);
    }
    setResult(null);
    setErrorMsg(null);
    await runCompareWithFiles(pair.baseline, pair.target, targetFmt, targetFmt);
  };

  const handleReset = () => {
    compareSeqRef.current += 1;
    clearActivePoll();
    if (activeTaskIdRef.current) {
      const tid = activeTaskIdRef.current;
      activeTaskIdRef.current = null;
      void cancelCompareTask(tid).catch(() => undefined);
    }
    setActiveTaskId(null);
    setRunning(false);
    setCancelling(false);
    setCancelledNotice(null);
    setBaselineFile(null);
    setTargetFile(null);
    setBaselineText('');
    setTargetText('');
    setDetection(null);
    setResult(null);
    setSelectedDiff(null);
    setErrorMsg(null);
    setUploadExpanded(true);
    setInspectorOpen(false);
    setJsonExpanded(false);
  };

  const handleReviewDiff = async (
    diffId: string,
    status: UnifiedReviewStatus,
    note: string
  ) => {
    if (!result) return;
    const updated = await reviewCompareDiff(result.taskId, diffId, status, note);
    setResult(updated);
    const refreshed = updated.differences.find((d) => d.diffId === diffId);
    if (refreshed) setSelectedDiff(refreshed);
  };

  const handleOpenRecent = async () => {
    const next = !showRecent;
    setShowRecent(next);
    if (next) {
      setLoadingRecent(true);
      try {
        const list = await listCompareTasks(
          formatOverride !== 'auto' ? { formatFamily: formatOverride, limit: 20 } : { limit: 20 }
        );
        setRecentTasks(list);
      } catch {
        setRecentTasks([]);
      } finally {
        setLoadingRecent(false);
      }
    }
  };

  const meta = FORMAT_META[formatOverride] || FORMAT_META.auto;
  const verdictTokens = result ? getVerdictStyleTokens(result.verdict) : null;
  const hasInputs =
    inputMode === 'paste'
      ? Boolean(baselineText.length > 0 || targetText.length > 0)
      : Boolean(baselineFile || targetFile);
  const canRun =
    inputMode === 'paste'
      ? Boolean(baselineText.length > 0 || targetText.length > 0) && !running
      : Boolean(baselineFile && targetFile) && !running && (detection == null || detection.compatible);

  // Keyboard shortcuts: Ctrl/Cmd+Enter to compare, Alt+ArrowUp/Down to step through differences
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key === 'Enter' && canRun) {
        e.preventDefault();
        void handleRunCompare();
        return;
      }
      if (e.altKey && result && result.differences.length > 0) {
        if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
          e.preventDefault();
          const curIdx = selectedDiff
            ? result.differences.findIndex((d) => d.diffId === selectedDiff.diffId)
            : -1;
          const delta = e.key === 'ArrowDown' ? 1 : -1;
          const base = curIdx >= 0 ? curIdx : 0;
          const nextIdx = (base + delta + result.differences.length) % result.differences.length;
          setSelectedDiff(result.differences[nextIdx]);
        }
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [canRun, handleRunCompare, result, selectedDiff]);

  const inputModeOptions: GlassRadioOption<'file' | 'paste'>[] = [
    {
      value: 'file',
      label: (
        <span className="inline-flex items-center gap-1.5">
          <Upload className="w-3.5 h-3.5" />
          文件上传
        </span>
      ),
    },
    {
      value: 'paste',
      label: (
        <span className="inline-flex items-center gap-1.5">
          <ClipboardPaste className="w-3.5 h-3.5" />
          直接粘贴
        </span>
      ),
    },
  ];

  const jsonScopeOptions: GlassRadioOption<JsonScope>[] = [
    { value: 'full', label: '完整协议' },
    { value: 'summary', label: '摘要' },
    { value: 'differences', label: '差异清单' },
    { value: 'coverage', label: '覆盖账本' },
  ];

  const formattedJsonText = useMemo(() => {
    if (!result || !jsonExpanded) return '';
    const scoped = buildUnifiedJsonScopePayload(result, jsonScope);
    const fullStr = JSON.stringify(scoped, null, 2);
    const q = jsonSearch.trim().toLowerCase();
    if (!q) return fullStr;
    return fullStr
      .split('\n')
      .filter((line) => line.toLowerCase().includes(q))
      .join('\n');
  }, [result, jsonExpanded, jsonScope, jsonSearch]);

  const handleCopyJson = async () => {
    if (!formattedJsonText) return;
    try {
      await navigator.clipboard.writeText(formattedJsonText);
      setCopiedJson(true);
      window.setTimeout(() => setCopiedJson(false), 1800);
    } catch {
      // Ignore clipboard permission denial
    }
  };

  const handleDownloadJson = () => {
    if (!result) return;
    const blob = new Blob([JSON.stringify(result, null, 2)], {
      type: 'application/json;charset=utf-8',
    });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `intellidiff-${result.formatFamily}-${result.taskId}.json`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
  };

  const renderViewer = () => {
    if (!result) return null;
    const hlLine = selectedDiff?.location?.lineStart ?? null;
    const hlPath = selectedDiff?.location?.path ?? null;
    const hlRecordKey = selectedDiff?.location?.recordKey ?? null;
    const hlRowIndex = selectedDiff?.location?.rowIndex ?? null;
    const hlBbox = selectedDiff?.location?.bbox ?? null;

    const selectByLine = (line: number) => {
      const matched = findMatchingDiffForLine(result.differences, line);
      if (matched) setSelectedDiff(matched);
    };

    const selectByPath = (path: string) => {
      const matched = result.differences.find((d) => d.location?.path === path);
      if (matched) setSelectedDiff(matched);
    };

    const selectByCsvRow = (recordKey: string, rowIndex: number | null) => {
      const matched = result.differences.find(
        (d) =>
          (recordKey && d.location?.recordKey === recordKey) ||
          (rowIndex != null && d.location?.rowIndex === rowIndex)
      );
      if (matched) setSelectedDiff(matched);
    };

    const selectByBbox = (bbox: number[]) => {
      const matched = findMatchingDiffForBbox(result.differences, bbox);
      if (matched) setSelectedDiff(matched);
    };

    switch (result.formatFamily) {
      case 'text':
        return (
          <TextDiffViewer
            result={result}
            highlightLine={hlLine}
            onSelectLine={selectByLine}
          />
        );
      case 'structured_data':
        return (
          <StructuredDataViewer
            result={result}
            highlightPath={hlPath}
            highlightRecordKey={hlRecordKey}
            highlightRowIndex={hlRowIndex}
            onSelectPath={selectByPath}
            onSelectCsvRow={selectByCsvRow}
          />
        );
      case 'image':
        return (
          <ImageDiffViewer
            result={result}
            highlightBbox={hlBbox}
            onSelectBbox={selectByBbox}
          />
        );
      case 'markdown':
        return (
          <MarkdownDiffViewer
            result={result}
            highlightLine={hlLine}
            onSelectLine={selectByLine}
          />
        );
      case 'code':
        return (
          <CodeDiffViewer
            result={result}
            highlightLine={hlLine}
            onSelectLine={selectByLine}
          />
        );
      default:
        return (
          <div className="p-6 text-[13px] text-ink-600">
            该格式（{result.formatFamily}）请使用对应的专用查看器检视。
          </div>
        );
    }
  };

  const baselineDisplayName =
    baselineFile?.name || String(result?.baselineArtifact?.name || '基准内容');
  const targetDisplayName =
    targetFile?.name || String(result?.targetArtifact?.name || '目标内容');

  return (
    <div className="space-y-8 sm:space-y-9">
      {/* Header Strip — No decorative heading icon per DESIGN.md */}
      <section className="flex flex-wrap items-center justify-between gap-3">
        <div className="min-w-0">
          <h2 className="wb-title truncate">{meta.label}</h2>
          <p className="wb-subtitle mt-0.5">{meta.hint}</p>
        </div>
        <div className="flex items-center gap-2 flex-wrap">
          {formatOverride !== 'pdf' && (
            <button
              type="button"
              onClick={() => void handleLoadDemo()}
              disabled={running}
              className="wb-btn-secondary inline-flex items-center gap-1.5 text-[12.5px]"
            >
              <Sparkles className="w-3.5 h-3.5 text-brand-600" />
              <span>加载示例</span>
            </button>
          )}
          <button
            type="button"
            onClick={() => void handleOpenRecent()}
            className={`wb-btn-secondary inline-flex items-center gap-1.5 text-[12.5px] ${
              showRecent ? 'is-active' : ''
            }`}
          >
            <History className="w-3.5 h-3.5" />
            <span>最近对比</span>
          </button>
          {(hasInputs || result) && (
            <button
              type="button"
              onClick={handleReset}
              className="wb-btn-secondary inline-flex items-center gap-1.5 text-[12.5px]"
            >
              <RotateCcw className="w-3.5 h-3.5" />
              <span>清空</span>
            </button>
          )}
        </div>
      </section>

      {/* Recent Tasks Drawer Strip */}
      {showRecent && (
        <section className="glass-panel rounded-none p-4 space-y-2.5">
          <div className="flex items-center justify-between">
            <span className="wb-card-title text-[13px]">
              最近对比任务（点击即可恢复结果与差异定位）
            </span>
            <button
              type="button"
              onClick={() => setShowRecent(false)}
              className="text-[12px] text-ink-500 hover:text-ink-900 transition-colors"
            >
              收起
            </button>
          </div>
          {loadingRecent ? (
            <div className="text-[12.5px] text-ink-500 flex items-center gap-2">
              <Loader2 className="w-3.5 h-3.5 animate-spin" />
              正在加载任务列表…
            </div>
          ) : recentTasks.length === 0 ? (
            <div className="text-[12.5px] text-ink-500">暂无已保存的对比任务</div>
          ) : (
            <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-2">
              {recentTasks.map((t) => {
                const vt = getVerdictStyleTokens(t.verdict);
                return (
                  <button
                    key={t.taskId}
                    type="button"
                    onClick={() => void handleLoadHistoricalTask(t.taskId)}
                    className="text-left px-3 py-2.5 border border-border-subtle bg-surface-0 hover:border-brand-600 rounded-[3px] transition-colors"
                  >
                    <div className="flex items-center justify-between gap-2 text-[12px]">
                      <span className="wb-mono text-ink-500 uppercase">{t.formatFamily}</span>
                      <span className={vt.badgeCls}>{t.verdict}</span>
                    </div>
                    <div className="text-[12.5px] text-ink-900 font-medium truncate mt-1">
                      {t.baselineFileName} vs {t.targetFileName}
                    </div>
                    <div className="text-[12px] text-ink-500 wb-mono mt-0.5">
                      {t.engineId} · {t.compareMode}
                    </div>
                  </button>
                );
              })}
            </div>
          )}
        </section>
      )}

      {/* Compact File & Telemetry Action Strip (replaces always-on 4-cell KPI strip) */}
      {result && !uploadExpanded ? (() => {
        const totalDiffs = result.differences.length;
        const effectiveDiffs = result.differences.filter((d) => d.noiseTier !== 'ignorable').length;
        const highCritCount = result.differences.filter(
          (d) => d.severity === 'critical' || d.severity === 'high'
        ).length;
        const elapsedMs =
          typeof result.summary?.elapsedMs === 'number' ? result.summary.elapsedMs : null;
        const subformatLabel =
          result.extensions.structured_data?.payload?.subformat ||
          result.extensions.code?.payload?.language ||
          null;

        return (
          <section className="glass-panel rounded-none px-4 py-2.5 flex flex-wrap items-center justify-between gap-2.5">
            <div className="flex items-center gap-2 min-w-0 flex-wrap text-[12.5px]">
              <span className="wb-badge wb-badge-brand uppercase wb-mono">
                {result.formatFamily}
                {subformatLabel ? `/${subformatLabel}` : ''}
              </span>
              {verdictTokens && (
                <span className={`wb-badge ${verdictTokens.badgeCls}`}>
                  {result.verdictLabel}
                </span>
              )}
              <span
                className="wb-mono wb-num text-[12px] text-ink-700 px-1.5 py-0.5 rounded bg-surface-1 border border-border-subtle"
                title={`总差异 ${totalDiffs} 项，其中有效差异 ${effectiveDiffs} 项`}
              >
                差异 {effectiveDiffs}
                {totalDiffs !== effectiveDiffs ? `/${totalDiffs}` : ''}
                {highCritCount > 0 ? ` · 高危 ${highCritCount}` : ''}
              </span>
              {!result.coverage.isComplete && (
                <span
                  className="wb-badge wb-badge-warning inline-flex items-center gap-1"
                  title={result.coverage.limitations[0] || '部分区域降级或未检'}
                >
                  <AlertTriangle className="w-3 h-3 shrink-0" />
                  <span>部分降级</span>
                </span>
              )}
              <span className="text-border-strong hidden sm:inline">|</span>
              <span className="font-medium text-ink-900 truncate max-w-[180px]" title={baselineDisplayName}>
                {baselineDisplayName}
              </span>
              <ArrowRight className="w-3.5 h-3.5 text-ink-400 shrink-0" />
              <span className="font-medium text-ink-900 truncate max-w-[180px]" title={targetDisplayName}>
                {targetDisplayName}
              </span>
              {elapsedMs != null && (
                <span className="wb-mono wb-num text-[11.5px] text-ink-500 hidden md:inline">
                  · {formatDurationMs(elapsedMs)}
                </span>
              )}
            </div>

            <div className="flex items-center gap-1.5 flex-wrap">
              <button
                type="button"
                onClick={() => setInspectorOpen((v) => !v)}
                className={`h-8 px-2.5 text-[12px] inline-flex items-center gap-1.5 ${
                  inspectorOpen ? 'wb-btn-primary' : 'wb-btn-secondary'
                }`}
                title="展开或收起右侧差异检视与复核抽屉"
              >
                {inspectorOpen ? (
                  <PanelRightClose className="w-3.5 h-3.5" />
                ) : (
                  <PanelRightOpen className="w-3.5 h-3.5" />
                )}
                <span>差异检视 ({effectiveDiffs})</span>
              </button>
              <button
                type="button"
                onClick={() => setJsonExpanded((v) => !v)}
                className={`h-8 px-2.5 text-[12px] inline-flex items-center gap-1.5 ${
                  jsonExpanded ? 'wb-btn-primary' : 'wb-btn-secondary'
                }`}
                title="展开或收起底层统一对比协议 JSON"
              >
                <Code2 className="w-3.5 h-3.5" />
                <span>JSON 协议</span>
              </button>
              <button
                type="button"
                onClick={() => setUploadExpanded(true)}
                className="wb-btn-secondary h-8 px-2.5 text-[12px] inline-flex items-center gap-1.5"
              >
                <ChevronDown className="w-3.5 h-3.5" />
                <span>更换文件</span>
              </button>
              {running ? (
                <div className="inline-flex items-center gap-1.5">
                  <span className="wb-badge wb-badge-brand inline-flex items-center gap-1 wb-mono wb-num">
                    <Loader2 className="w-3 h-3 animate-spin" />
                    <span>
                      比对中{liveRunElapsedLabel ? ` ${liveRunElapsedLabel}` : '…'}
                    </span>
                  </span>
                  <StopCompareButton
                    onStop={() => void handleStopCompare()}
                    cancelling={cancelling}
                    size="sm"
                  />
                </div>
              ) : (
                canRun && (
                  <button
                    type="button"
                    disabled={running}
                    onClick={() => void handleRunCompare()}
                    className="wb-btn-secondary h-8 px-2.5 text-[12px] inline-flex items-center gap-1.5"
                  >
                    <RefreshCw className="w-3.5 h-3.5" />
                    <span>重跑</span>
                  </button>
                )
              )}
            </div>
          </section>
        );
      })()
      : (
        /* Expanded Input & Options Panel */
        <section className="glass-panel rounded-none p-4 sm:p-5 space-y-4">
          {/* Top Mode Bar: File Upload vs Direct Paste + Templates + Swap + Collapse */}
          <div className="flex flex-wrap items-center justify-between gap-2.5 pb-3 border-b border-border-subtle">
            <div className="flex flex-wrap items-center gap-2.5">
              {canPasteHere && (
                <GlassRadioGroup
                  ariaLabel="输入方式"
                  value={inputMode}
                  options={inputModeOptions}
                  onChange={setInputMode}
                />
              )}

              {/* Format selector when pasting in /compare/new */}
              {inputMode === 'paste' && !isLockedFormat && (
                <select
                  value={autoPasteKind}
                  onChange={(e) => setAutoPasteKind(e.target.value as PasteSubformat)}
                  className="wb-input h-8 px-2.5 text-[12.5px]"
                  aria-label="粘贴内容格式"
                >
                  <option value="txt">粘贴格式：纯文本 (TXT)</option>
                  <option value="json">粘贴格式：JSON</option>
                  <option value="xml">粘贴格式：XML</option>
                  <option value="yaml">粘贴格式：YAML</option>
                  <option value="csv">粘贴格式：CSV</option>
                  <option value="md">粘贴格式：Markdown</option>
                  <option value="code">粘贴格式：代码</option>
                </select>
              )}

              {/* Quick Compare Templates */}
              {templates.length > 0 && (
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="text-[12px] text-ink-500">常用模板：</span>
                  {templates.map((tpl) => (
                    <button
                      key={tpl.id}
                      type="button"
                      title={tpl.description}
                      onClick={() => applyPrefsPatch(tpl.apply)}
                      className="wb-btn-secondary h-7 px-2.5 text-[12px]"
                    >
                      {tpl.label}
                    </button>
                  ))}
                </div>
              )}
            </div>

            <div className="flex items-center gap-2">
              <button
                type="button"
                disabled={!hasInputs}
                onClick={handleSwapSides}
                className="wb-btn-secondary h-8 px-2.5 text-[12px] inline-flex items-center gap-1.5 disabled:opacity-40"
                title="互换基准与目标两侧内容"
              >
                <ArrowLeftRight className="w-3.5 h-3.5" />
                <span>互换基准/目标</span>
              </button>
              {result && (
                <button
                  type="button"
                  onClick={() => setUploadExpanded(false)}
                  className="wb-btn-secondary h-8 px-2.5 text-[12px] inline-flex items-center gap-1"
                >
                  <ChevronUp className="w-3.5 h-3.5" />
                  <span>收起为文件条</span>
                </button>
              )}
            </div>
          </div>

          {/* Dual Input Area: File Dropzones OR Direct Paste Textareas */}
          {inputMode === 'paste' && canPasteHere ? (
            <div className="wb-hairline-grid grid-cols-1 md:grid-cols-2 border border-border-subtle">
              <div className="wb-hairline-cell p-3.5 space-y-2 bg-surface-0">
                <div className="flex items-center justify-between text-[12px]">
                  <span className="font-semibold text-ink-900">基准内容（旧版 / 源）</span>
                  <span className="wb-mono wb-num text-ink-500">
                    {baselineText.length} 字符 · {baselineText ? baselineText.split('\n').length : 0} 行
                  </span>
                </div>
                <textarea
                  value={baselineText}
                  onChange={(e) => setBaselineText(e.target.value)}
                  rows={9}
                  spellCheck={false}
                  placeholder="在此直接输入或粘贴基准文本 / JSON / XML / YAML / CSV / Markdown / 代码…"
                  className="wb-input w-full p-3 text-[13px] wb-mono leading-relaxed resize-y"
                />
              </div>

              <div className="wb-hairline-cell p-3.5 space-y-2 bg-surface-0">
                <div className="flex items-center justify-between text-[12px]">
                  <span className="font-semibold text-ink-900">目标内容（新版 / 待核）</span>
                  <span className="wb-mono wb-num text-ink-500">
                    {targetText.length} 字符 · {targetText ? targetText.split('\n').length : 0} 行
                  </span>
                </div>
                <textarea
                  value={targetText}
                  onChange={(e) => setTargetText(e.target.value)}
                  rows={9}
                  spellCheck={false}
                  placeholder="在此直接输入或粘贴目标内容，提交后复用统一引擎、安全校验与差异证据流…"
                  className="wb-input w-full p-3 text-[13px] wb-mono leading-relaxed resize-y"
                />
              </div>
            </div>
          ) : (
            <div className="wb-hairline-grid grid-cols-1 md:grid-cols-2 border border-border-subtle">
              {/* Baseline Drop Slot */}
              <div
                onDragOver={(e) => {
                  e.preventDefault();
                  if (dragTarget !== 'baseline') setDragTarget('baseline');
                }}
                onDragLeave={() => {
                  if (dragTarget === 'baseline') setDragTarget(null);
                }}
                onDrop={(e) => {
                  e.preventDefault();
                  setDragTarget(null);
                  const f = e.dataTransfer.files?.[0] || null;
                  handleSelectFile('baseline', f);
                }}
                className={`wb-hairline-cell p-4 flex flex-col justify-between gap-2.5 transition-colors ${
                  dragTarget === 'baseline' ? 'bg-brand-50/60' : 'bg-surface-0'
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="text-[12.5px] font-semibold text-ink-900">基准文档（旧版 / 源）</span>
                  {detection?.baseline && (
                    <span className="wb-badge wb-badge-brand wb-mono">
                      {detection.baseline.formatFamily}
                      {detection.baseline.subformat ? ` · ${detection.baseline.subformat}` : ''}
                    </span>
                  )}
                </div>
                <input
                  ref={baseInputRef}
                  type="file"
                  accept={meta.accept}
                  className="hidden"
                  onChange={(e) => {
                    const f = e.target.files?.[0] || null;
                    handleSelectFile('baseline', f);
                    e.currentTarget.value = '';
                  }}
                />
                <button
                  type="button"
                  onClick={() => baseInputRef.current?.click()}
                  className={`wb-drop w-full py-4 px-3 text-center transition-colors ${
                    dragTarget === 'baseline' ? 'border-brand-600 bg-brand-50/40' : ''
                  }`}
                >
                  <Upload className="w-4 h-4 mx-auto text-ink-500 mb-1" />
                  <div className="text-[13px] font-medium text-ink-900 truncate">
                    {baselineFile ? baselineFile.name : '点击或拖拽基准文件至此'}
                  </div>
                  <div className="text-[12px] text-ink-500 wb-mono wb-num mt-0.5">
                    {baselineFile ? formatFileSize(baselineFile.size) : '自动通过魔数与结构特征校验格式'}
                  </div>
                </button>
              </div>

              {/* Target Drop Slot */}
              <div
                onDragOver={(e) => {
                  e.preventDefault();
                  if (dragTarget !== 'target') setDragTarget('target');
                }}
                onDragLeave={() => {
                  if (dragTarget === 'target') setDragTarget(null);
                }}
                onDrop={(e) => {
                  e.preventDefault();
                  setDragTarget(null);
                  const f = e.dataTransfer.files?.[0] || null;
                  handleSelectFile('target', f);
                }}
                className={`wb-hairline-cell p-4 flex flex-col justify-between gap-2.5 transition-colors ${
                  dragTarget === 'target' ? 'bg-brand-50/60' : 'bg-surface-0'
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="text-[12.5px] font-semibold text-ink-900">目标文档（新版 / 待核）</span>
                  {detection?.target && (
                    <span className="wb-badge wb-badge-brand wb-mono">
                      {detection.target.formatFamily}
                      {detection.target.subformat ? ` · ${detection.target.subformat}` : ''}
                    </span>
                  )}
                </div>
                <input
                  ref={targetInputRef}
                  type="file"
                  accept={meta.accept}
                  className="hidden"
                  onChange={(e) => {
                    const f = e.target.files?.[0] || null;
                    handleSelectFile('target', f);
                    e.currentTarget.value = '';
                  }}
                />
                <button
                  type="button"
                  onClick={() => targetInputRef.current?.click()}
                  className={`wb-drop w-full py-4 px-3 text-center transition-colors ${
                    dragTarget === 'target' ? 'border-brand-600 bg-brand-50/40' : ''
                  }`}
                >
                  <Upload className="w-4 h-4 mx-auto text-ink-500 mb-1" />
                  <div className="text-[13px] font-medium text-ink-900 truncate">
                    {targetFile ? targetFile.name : '点击或拖拽目标文件至此'}
                  </div>
                  <div className="text-[12px] text-ink-500 wb-mono wb-num mt-0.5">
                    {targetFile ? formatFileSize(targetFile.size) : '与基准文件魔数一致性校验'}
                  </div>
                </button>
              </div>
            </div>
          )}

          {/* Engine Options Toolbar — Format router shown ONLY on /compare/new */}
          <div className="border-t border-border-subtle pt-3 flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-wrap items-center gap-3 text-[12.5px]">
              {!isLockedFormat && inputMode === 'file' && (
                <label className="flex items-center gap-1.5 text-ink-700">
                  <span>格式路由</span>
                  <select
                    value={formatOverride}
                    onChange={(e) => setFormatOverride(e.target.value as FormatFamily | 'auto')}
                    className="wb-input h-8 px-2 text-[12.5px]"
                  >
                    <option value="auto">自动识别</option>
                    <option value="text">纯文本 (TXT)</option>
                    <option value="structured_data">结构化数据 (JSON/XML/YAML/CSV)</option>
                    <option value="image">图片视觉 (PNG/JPEG/BMP/TIFF/WebP)</option>
                    <option value="markdown">Markdown 文档</option>
                    <option value="code">多语言代码</option>
                    <option value="pdf">PDF 专业工作台</option>
                  </select>
                </label>
              )}

              {/* Text Options */}
              {effectiveFormat === 'text' && (
                <>
                  <select
                    value={prefs.textMode}
                    onChange={(e) =>
                      updatePref('textMode', e.target.value as 'strict' | 'normalized' | 'paragraph')
                    }
                    className="wb-input h-8 px-2 text-[12.5px]"
                    aria-label="文本对比模式"
                  >
                    <option value="strict">严格模式</option>
                    <option value="normalized">规范化模式</option>
                    <option value="paragraph">段落模式</option>
                  </select>
                  <select
                    value={prefs.inlineGranularity}
                    onChange={(e) => updatePref('inlineGranularity', e.target.value as 'word' | 'char')}
                    className="wb-input h-8 px-2 text-[12.5px]"
                    aria-label="行内粒度"
                  >
                    <option value="word">词级高亮</option>
                    <option value="char">字符级高亮</option>
                  </select>
                  <button
                type="button"
                role="switch"
                aria-checked={prefs.ignoreWhitespace}
                onClick={() => updatePref('ignoreWhitespace', !prefs.ignoreWhitespace)}
                className={`wb-switch ${prefs.ignoreWhitespace ? 'is-on' : ''}`}
              >
                <span className="wb-switch-knob" aria-hidden="true" />
                <span>忽略空白</span>
              </button>
                  <button
                type="button"
                role="switch"
                aria-checked={prefs.ignoreBlankLines}
                onClick={() => updatePref('ignoreBlankLines', !prefs.ignoreBlankLines)}
                className={`wb-switch ${prefs.ignoreBlankLines ? 'is-on' : ''}`}
              >
                <span className="wb-switch-knob" aria-hidden="true" />
                <span>忽略空行</span>
              </button>
                  <button
                type="button"
                role="switch"
                aria-checked={prefs.ignoreCase}
                onClick={() => updatePref('ignoreCase', !prefs.ignoreCase)}
                className={`wb-switch ${prefs.ignoreCase ? 'is-on' : ''}`}
              >
                <span className="wb-switch-knob" aria-hidden="true" />
                <span>忽略大小写</span>
              </button>
                </>
              )}

              {/* Structured Data Options */}
              {effectiveFormat === 'structured_data' && (
                <>
                  <select
                    value={prefs.structuredSub}
                    onChange={(e) => updatePref('structuredSub', e.target.value as StructuredSubformat)}
                    className="wb-input h-8 px-2 text-[12.5px]"
                    aria-label="数据格式"
                    title="选择结构化子格式（用于粘贴输入与内置示例）"
                  >
                    <option value="json">格式：JSON</option>
                    <option value="xml">格式：XML</option>
                    <option value="yaml">格式：YAML</option>
                    <option value="csv">格式：CSV</option>
                  </select>
                  <select
                    value={prefs.arrayMatchMode}
                    onChange={(e) =>
                      updatePref('arrayMatchMode', e.target.value as 'positional' | 'by_key' | 'unordered')
                    }
                    className="wb-input h-8 px-2 text-[12.5px]"
                    aria-label="数组匹配策略"
                  >
                    <option value="positional">数组按位置</option>
                    <option value="by_key">数组按主键</option>
                    <option value="unordered">数组忽略顺序</option>
                  </select>
                  {prefs.arrayMatchMode === 'by_key' && (
                    <input
                      type="text"
                      value={prefs.arrayKeyField}
                      onChange={(e) => updatePref('arrayKeyField', e.target.value)}
                      placeholder="数组键字段 (如 code)"
                      className="wb-input h-8 w-32 px-2 text-[12.5px]"
                    />
                  )}
                  <input
                    type="text"
                    value={prefs.csvPrimaryKey}
                    onChange={(e) => updatePref('csvPrimaryKey', e.target.value)}
                    placeholder="CSV 主键列 (逗号分隔)"
                    className="wb-input h-8 w-40 px-2 text-[12.5px]"
                  />
                  <button
                type="button"
                role="switch"
                aria-checked={prefs.ignoreKeyOrder}
                onClick={() => updatePref('ignoreKeyOrder', !prefs.ignoreKeyOrder)}
                className={`wb-switch ${prefs.ignoreKeyOrder ? 'is-on' : ''}`}
              >
                <span className="wb-switch-knob" aria-hidden="true" />
                <span>忽略键序</span>
              </button>
                  <button
                type="button"
                role="switch"
                aria-checked={prefs.xmlIgnoreComments}
                onClick={() => updatePref('xmlIgnoreComments', !prefs.xmlIgnoreComments)}
                className={`wb-switch ${prefs.xmlIgnoreComments ? 'is-on' : ''}`}
              >
                <span className="wb-switch-knob" aria-hidden="true" />
                <span>忽略 XML 注释</span>
              </button>
                </>
              )}

              {/* Image Options */}
              {effectiveFormat === 'image' && (
                <>
                  <select
                    value={prefs.imageMode}
                    onChange={(e) =>
                      updatePref(
                        'imageMode',
                        e.target.value as 'visual_content' | 'strict_pixel' | 'aligned_visual' | 'ocr_text'
                      )
                    }
                    className="wb-input h-8 px-2 text-[12.5px]"
                    aria-label="图像对比模式"
                  >
                    <option value="visual_content">视觉内容模式</option>
                    <option value="strict_pixel">严格像素模式</option>
                    <option value="aligned_visual">对齐视觉模式</option>
                    <option value="ocr_text">图文 OCR 模式</option>
                  </select>
                  <label className="inline-flex items-center gap-2 text-ink-700 wb-mono wb-num">
                    <span>阈值 {prefs.pixelThreshold}</span>
                    <input
                      type="range"
                      min={0}
                      max={60}
                      value={prefs.pixelThreshold}
                      onChange={(e) => updatePref('pixelThreshold', Number(e.target.value))}
                      className="w-24 accent-[#2563eb]"
                    />
                  </label>
                  <button
                type="button"
                role="switch"
                aria-checked={prefs.ignoreAlpha}
                onClick={() => updatePref('ignoreAlpha', !prefs.ignoreAlpha)}
                className={`wb-switch ${prefs.ignoreAlpha ? 'is-on' : ''}`}
              >
                <span className="wb-switch-knob" aria-hidden="true" />
                <span>忽略 Alpha 通道</span>
              </button>
                </>
              )}

              {/* Markdown Options */}
              {effectiveFormat === 'markdown' && (
                <>
                  <select
                    value={prefs.mdMode}
                    onChange={(e) =>
                      updatePref('mdMode', e.target.value as 'comprehensive' | 'source_only' | 'structural' | 'rendered')
                    }
                    className="wb-input h-8 px-2 text-[12.5px]"
                    aria-label="Markdown 对比模式"
                  >
                    <option value="comprehensive">综合三层比对</option>
                    <option value="source_only">仅源码层</option>
                    <option value="structural">仅结构 AST 层</option>
                    <option value="rendered">仅渲染效果层</option>
                  </select>
                  <button
                type="button"
                role="switch"
                aria-checked={prefs.mdIgnoreFormattingOnly}
                onClick={() => updatePref('mdIgnoreFormattingOnly', !prefs.mdIgnoreFormattingOnly)}
                className={`wb-switch ${prefs.mdIgnoreFormattingOnly ? 'is-on' : ''}`}
              >
                <span className="wb-switch-knob" aria-hidden="true" />
                <span>折叠仅格式差异</span>
              </button>
                </>
              )}

              {/* Code Options */}
              {effectiveFormat === 'code' && (
                <>
                  <select
                    value={prefs.codeMode}
                    onChange={(e) =>
                      updatePref(
                        'codeMode',
                        e.target.value as 'ast_structural' | 'standard' | 'ignore_comments' | 'ignore_format'
                      )
                    }
                    className="wb-input h-8 px-2 text-[12.5px]"
                    aria-label="代码对比模式"
                  >
                    <option value="ast_structural">AST / 结构语义模式</option>
                    <option value="standard">标准全量模式</option>
                    <option value="ignore_comments">忽略注释模式</option>
                    <option value="ignore_format">忽略空白格式模式</option>
                  </select>
                  <select
                    value={prefs.codeLang}
                    onChange={(e) => updatePref('codeLang', e.target.value)}
                    className="wb-input h-8 px-2 text-[12.5px]"
                    aria-label="编程语言"
                  >
                    <option value="auto">语言: 自动识别</option>
                    <option value="python">Python (原生 AST)</option>
                    <option value="typescript">TypeScript</option>
                    <option value="javascript">JavaScript</option>
                    <option value="java">Java</option>
                    <option value="go">Go</option>
                    <option value="rust">Rust</option>
                    <option value="cpp">C / C++</option>
                    <option value="sql">SQL</option>
                    <option value="html">HTML</option>
                    <option value="css">CSS</option>
                    <option value="shell">Shell</option>
                  </select>
                </>
              )}
            </div>

            <div className="flex items-center gap-2.5">
              {detecting && (
                <span className="text-[12px] text-ink-500 inline-flex items-center gap-1">
                  <Loader2 className="w-3.5 h-3.5 animate-spin" />
                  识别格式中…
                </span>
              )}
              {inputMode === 'file' && detection && !detection.compatible && (
                <span className="text-[12px] text-danger inline-flex items-center gap-1">
                  <AlertTriangle className="w-3.5 h-3.5 shrink-0" />
                  {detection.baseline.spoofingReason ||
                    detection.target?.spoofingReason ||
                    '双侧格式不兼容或暂不支持'}
                </span>
              )}
              {inputMode === 'file' &&
              detection?.compatible &&
              detection.baseline.formatFamily === 'pdf' &&
              onSwitchToPdf ? (
                <button
                  type="button"
                  onClick={() => onSwitchToPdf(baselineFile || undefined, targetFile || undefined)}
                  className="wb-btn-primary h-9 px-4 text-[13px] inline-flex items-center gap-1.5"
                >
                  <span>进入 PDF 对比工作台</span>
                  <ArrowRight className="w-3.5 h-3.5" />
                </button>
              ) : (
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    disabled={!canRun}
                    onClick={() => void handleRunCompare()}
                    title="快捷键：Ctrl+Enter"
                    className="wb-btn-primary h-9 px-4 text-[13px] inline-flex items-center gap-1.5"
                  >
                    {running ? (
                      <Loader2 className="w-3.5 h-3.5 animate-spin" />
                    ) : result ? (
                      <RefreshCw className="w-3.5 h-3.5" />
                    ) : (
                      <Play className="w-3.5 h-3.5" />
                    )}
                    <span>
                      {running
                        ? `比对执行中…${liveRunElapsedLabel ? ` ${liveRunElapsedLabel}` : ''}`
                        : result
                          ? '重新比对'
                          : '开始比对'}
                    </span>
                  </button>
                  {running && (
                    <StopCompareButton
                      onStop={() => void handleStopCompare()}
                      cancelling={cancelling}
                      size="md"
                    />
                  )}
                </div>
              )}
            </div>
          </div>

          {running && activeTaskId && (
            <div className="px-3.5 py-2 bg-brand-50/55 border border-brand-200 text-ink-700 text-[12px] flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2 min-w-0">
                <Loader2 className="w-3.5 h-3.5 text-brand-600 animate-spin shrink-0" />
                <span className="truncate">
                  后台比对任务 <span className="wb-mono font-medium text-ink-900">{activeTaskId}</span> 正在执行，可随时点击「停止对比」终止任务并释放资源。
                </span>
              </div>
              {liveRunElapsedLabel && (
                <span className="wb-mono wb-num text-ink-500 shrink-0">{liveRunElapsedLabel}</span>
              )}
            </div>
          )}

          {cancelledNotice && !running && (
            <div className="px-3.5 py-2.5 bg-surface-1 border border-border-strong text-ink-700 text-[12.5px] flex items-center justify-between gap-2">
              <div className="flex items-center gap-2 min-w-0">
                <Ban className="w-4 h-4 text-ink-500 shrink-0" />
                <span>{cancelledNotice}</span>
              </div>
              <button
                type="button"
                onClick={() => setCancelledNotice(null)}
                className="text-[12px] text-ink-500 hover:text-ink-900 shrink-0"
              >
                关闭提示
              </button>
            </div>
          )}

          {errorMsg && (
            <div className="px-3.5 py-2.5 bg-danger-soft/70 border border-danger-line text-danger text-[12.5px] flex items-center gap-2">
              <AlertTriangle className="w-4 h-4 shrink-0" />
              <span>{errorMsg}</span>
            </div>
          )}
        </section>
      )}

      {/* Full-Width Specialized Viewer + On-Demand Diff Inspector & JSON Protocol Drawers */}
      {result && verdictTokens && (
        <>
          <section
            ref={workspaceSectionRef}
            className={`dir-sheet rounded-none grid grid-cols-1 min-h-[580px] ${
              inspectorOpen ? 'xl:grid-cols-[minmax(0,1fr)_360px]' : ''
            }`}
          >
            <div
              className={`min-h-[520px] max-h-[820px] flex flex-col min-w-0 ${
                inspectorOpen ? 'border-b xl:border-b-0 xl:border-r border-border-subtle' : ''
              }`}
            >
              <ViewerErrorBoundary resetKey={`${result.taskId}-${result.formatFamily}`}>
                {renderViewer()}
              </ViewerErrorBoundary>
            </div>

            {inspectorOpen && (
              <div className="min-h-[420px] max-h-[820px] flex flex-col min-w-0 bg-surface-0">
                <div className="px-3.5 py-2 border-b border-border-subtle bg-surface-1 flex items-center justify-between gap-2 shrink-0">
                  <div className="flex items-center gap-2 min-w-0">
                    <span className="text-[12.5px] font-semibold text-ink-900 truncate">
                      差异检视与复核
                    </span>
                    <span className="wb-mono wb-num text-[11.5px] text-ink-500">
                      {result.engineId} · v{result.engineVersion}
                    </span>
                  </div>
                  <button
                    type="button"
                    onClick={() => setInspectorOpen(false)}
                    className="wb-btn-secondary h-7 w-7 inline-flex items-center justify-center p-0"
                    title="收起差异检视抽屉"
                    aria-label="收起差异检视抽屉"
                  >
                    <X className="w-3.5 h-3.5" />
                  </button>
                </div>
                <div className="flex-1 min-h-0 flex flex-col">
                  <UnifiedDiffInspector
                    result={result}
                    selectedDiffId={selectedDiff?.diffId ?? null}
                    onSelectDiff={(diff) => setSelectedDiff(diff)}
                    onReviewDiff={handleReviewDiff}
                  />
                </div>
              </div>
            )}
          </section>

          {/* On-Demand JSON Observability Drawer (Opened from Action Strip) */}
          {jsonExpanded && (
            <section className="glass-panel rounded-none">
              <div className="px-4 py-3 flex items-center justify-between gap-3 flex-wrap">
                <div className="flex items-center gap-2 min-w-0">
                  <Code2 className="w-4 h-4 text-brand-600 shrink-0" />
                  <span className="wb-card-title text-[13.5px]">JSON 对比协议</span>
                  <span className="wb-meta wb-mono text-[12px] hidden sm:inline">
                    {result.protocolVersion} · {result.differences.length} 项差异
                  </span>
                </div>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={handleDownloadJson}
                    className="wb-btn-secondary h-8 px-2.5 text-[12px] inline-flex items-center gap-1.5"
                  >
                    <Download className="w-3.5 h-3.5" />
                    <span>下载 JSON</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => setJsonExpanded(false)}
                    className="wb-btn-secondary h-8 px-3 text-[12px] inline-flex items-center gap-1.5"
                  >
                    <X className="w-3.5 h-3.5" />
                    <span>关闭</span>
                  </button>
                </div>
              </div>

              <div className="border-t border-border-subtle">
                <div className="wb-hairline-grid grid-cols-2 lg:grid-cols-4 border-b border-border-subtle">
                  <div className="wb-hairline-cell px-4 py-2.5">
                    <div className="wb-meta">任务编号</div>
                    <div className="wb-mono text-[12px] text-ink-900 truncate mt-0.5">{result.taskId}</div>
                  </div>
                  <div className="wb-hairline-cell px-4 py-2.5">
                    <div className="wb-meta">协议版本</div>
                    <div className="wb-mono text-[12px] text-ink-900 truncate mt-0.5">
                      {result.protocolVersion}
                    </div>
                  </div>
                  <div className="wb-hairline-cell px-4 py-2.5">
                    <div className="wb-meta">差异条目</div>
                    <div className="wb-mono wb-num text-[12px] text-ink-900 mt-0.5">
                      {result.differences.length} 项
                    </div>
                  </div>
                  <div className="wb-hairline-cell px-4 py-2.5">
                    <div className="wb-meta">覆盖账本</div>
                    <div className="wb-mono text-[12px] text-ink-900 mt-0.5">
                      {result.coverage.completeness}
                    </div>
                  </div>
                </div>

                <div className="px-4 py-2.5 bg-surface-1 border-b border-border-subtle flex items-center justify-between flex-wrap gap-2.5">
                  <GlassRadioGroup
                    ariaLabel="JSON 视图范围"
                    value={jsonScope}
                    options={jsonScopeOptions}
                    onChange={setJsonScope}
                  />
                  <div className="flex items-center gap-2">
                    <div className="relative">
                      <Search className="w-3.5 h-3.5 text-ink-400 absolute left-2.5 top-1/2 -translate-y-1/2 pointer-events-none" />
                      <input
                        type="text"
                        value={jsonSearch}
                        onChange={(e) => setJsonSearch(e.target.value)}
                        placeholder="过滤 JSON 行..."
                        className="wb-input h-8 pl-8 pr-2.5 text-[12px] w-44"
                      />
                    </div>
                    <button
                      type="button"
                      onClick={() => void handleCopyJson()}
                      className="wb-btn-secondary h-8 px-2.5 text-[12px] inline-flex items-center gap-1.5"
                    >
                      {copiedJson ? (
                        <>
                          <Check className="w-3.5 h-3.5 text-success" />
                          <span>已复制</span>
                        </>
                      ) : (
                        <>
                          <Copy className="w-3.5 h-3.5" />
                          <span>复制 JSON</span>
                        </>
                      )}
                    </button>
                  </div>
                </div>

                <pre className="p-4 bg-surface-0 text-[12px] wb-mono text-ink-800 overflow-auto max-h-[380px] leading-relaxed">
                  {formattedJsonText || '// 无匹配行'}
                </pre>
              </div>
            </section>
          )}
        </>
      )}
    </div>
  );
};

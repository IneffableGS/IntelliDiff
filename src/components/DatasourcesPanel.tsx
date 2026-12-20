import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  Loader2,
  PlugZap,
  RefreshCw,
  X,
  XCircle,
} from 'lucide-react';
import { apiJson } from '../utils/api';
import { GlassRadioGroup } from './GlassRadioGroup';

interface BatchHealthSnapshot {
  batchReady?: boolean;
  s3Configured?: boolean;
  pipelineMode?: string;
  oracleConfigured?: boolean;
  oracleDriverAvailable?: boolean;
  oracleMissingFields?: string[];
  vendorPdfDirReady?: boolean;
  vendorPdfDirError?: string;
  oldContractDir?: string;
  oldContractDirReady?: boolean;
  concurrency?: number;
  workerMode?: string;
}

interface SourceCheckDetail {
  ok?: boolean;
  message?: string;
}

interface ConnectionCheckResult {
  ok?: boolean;
  message?: string;
  s3?: SourceCheckDetail;
  oracle?: SourceCheckDetail;
  local?: SourceCheckDetail;
}

export interface DatasourcesPanelProps {
  scanPrefix: string;
  oldSourceMode: 'LOCAL_DIR' | 'S3_PREFIX';
  oldScanPrefix: string;
  onChangeScanPrefix: (value: string) => void;
  onChangeOldSourceMode: (value: 'LOCAL_DIR' | 'S3_PREFIX') => void;
  onChangeOldScanPrefix: (value: string) => void;
}

function hasPathTraversal(val: string): boolean {
  return val.includes('..');
}

function formatTodayDefaultPrefix(): string {
  const now = new Date();
  const mm = String(now.getMonth() + 1).padStart(2, '0');
  const dd = String(now.getDate()).padStart(2, '0');
  return `ppf/new/${mm}/${dd}/`;
}

function formatPipelineLabel(mode?: string): string {
  if (!mode) return '未识别';
  if (mode === 'QINGCLOUD_ORACLE') return '青云对象存储 + Oracle 索引';
  if (mode === 'QINGCLOUD_LOCAL') return '青云对象存储 + 本地基准目录';
  return mode;
}

export const DatasourcesPanel: React.FC<DatasourcesPanelProps> = ({
  scanPrefix,
  oldSourceMode,
  oldScanPrefix,
  onChangeScanPrefix,
  onChangeOldSourceMode,
  onChangeOldScanPrefix,
}) => {
  const [health, setHealth] = useState<BatchHealthSnapshot | null>(null);
  const [loadingHealth, setLoadingHealth] = useState(false);
  const [healthError, setHealthError] = useState<string | null>(null);
  const [checkedAt, setCheckedAt] = useState<string>('');

  const [testingConn, setTestingConn] = useState(false);
  const [connResult, setConnResult] = useState<ConnectionCheckResult | null>(null);
  const [connError, setConnError] = useState<string | null>(null);

  const fetchHealth = useCallback(async () => {
    setLoadingHealth(true);
    setHealthError(null);
    try {
      const { response, data } = await apiJson<{
        data?: BatchHealthSnapshot & { health?: BatchHealthSnapshot };
        error?: { message?: string };
      }>('/api/v1/batch/health');
      if (response.ok && data?.data) {
        const snapshot = data.data.health ?? data.data;
        setHealth(snapshot);
      } else {
        setHealthError(data?.error?.message || `读取数据源状态失败 (HTTP ${response.status})`);
      }
    } catch (err) {
      setHealthError(err instanceof Error ? err.message : '无法获取数据源实时状态');
    } finally {
      setCheckedAt(new Date().toLocaleTimeString('zh-CN'));
      setLoadingHealth(false);
    }
  }, []);

  const runConnectionTest = useCallback(async () => {
    setTestingConn(true);
    setConnError(null);
    try {
      const { response, data } = await apiJson<{
        data?: ConnectionCheckResult;
        error?: { message?: string };
      }>('/api/v1/batch/connections/check', { method: 'POST' });
      if (response.ok && data?.data) {
        setConnResult(data.data);
        await fetchHealth();
      } else {
        setConnError(data?.error?.message || `数据源连通性测试失败 (HTTP ${response.status})`);
      }
    } catch (err) {
      setConnError(err instanceof Error ? err.message : '数据源连通性测试请求异常');
    } finally {
      setTestingConn(false);
    }
  }, [fetchHealth]);

  useEffect(() => {
    void fetchHealth();
  }, [fetchHealth]);

  const todayPrefix = useMemo(() => formatTodayDefaultPrefix(), []);
  const scanPrefixInvalid = hasPathTraversal(scanPrefix);
  const oldScanPrefixInvalid = hasPathTraversal(oldScanPrefix);

  const checkItems: Array<{ key: string; label: string; detail?: SourceCheckDetail }> = useMemo(() => {
    if (!connResult) return [];
    const items: Array<{ key: string; label: string; detail?: SourceCheckDetail }> = [];
    if (connResult.s3) items.push({ key: 's3', label: '新平台对象存储 (S3 / OBS)', detail: connResult.s3 });
    if (connResult.oracle) items.push({ key: 'oracle', label: 'Oracle 合同索引库', detail: connResult.oracle });
    if (connResult.local) items.push({ key: 'local', label: '本地基准目录', detail: connResult.local });
    return items;
  }, [connResult]);

  return (
    <section
      id="settings-datasources"
      className="space-y-5 scroll-mt-32"
      aria-label="数据源管理与连通性配置"
    >
      {/* Module 1: Live Datasource Status Strip */}
      <div className="glass-panel rounded-none p-5 sm:p-6 space-y-4">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="space-y-1">
            <div className="flex flex-wrap items-center gap-2.5">
              <h3 className="wb-subtitle">数据源接入状态</h3>
              {health?.pipelineMode && (
                <span className="wb-badge wb-badge-brand">
                  {formatPipelineLabel(health.pipelineMode)}
                </span>
              )}
            </div>
            <p className="wb-meta">
              实时监测新平台对象存储、旧平台基准源与索引库就绪状态；源 PDF 保持原位只读，密钥仅由服务端托管。
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {checkedAt && (
              <span className="wb-mono text-[12px] text-ink-500">已同步 {checkedAt}</span>
            )}
            <button
              type="button"
              onClick={() => void runConnectionTest()}
              disabled={testingConn}
              className="wb-btn-primary h-9 px-3 text-[13px] inline-flex items-center gap-1.5"
            >
              {testingConn ? (
                <Loader2 className="w-3.5 h-3.5 animate-spin" />
              ) : (
                <PlugZap className="w-3.5 h-3.5" />
              )}
              <span>{testingConn ? '正在测试连通性…' : '实测数据源连通性'}</span>
            </button>
            <button
              type="button"
              onClick={() => void fetchHealth()}
              disabled={loadingHealth}
              className="wb-btn-secondary h-9 px-3 text-[13px] inline-flex items-center gap-1.5"
            >
              {loadingHealth ? (
                <Loader2 className="w-3.5 h-3.5 animate-spin" />
              ) : (
                <RefreshCw className="w-3.5 h-3.5" />
              )}
              <span>刷新状态</span>
            </button>
          </div>
        </div>

        {healthError && (
          <div
            role="alert"
            className="rounded-[3px] border border-danger-line bg-danger-soft px-3.5 py-2.5 text-[13px] text-danger"
          >
            {healthError}
          </div>
        )}

        <div className="wb-hairline-grid grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4">
          <div className="wb-hairline-cell p-4 space-y-1.5">
            <div className="wb-meta">新平台对象存储</div>
            <div className="flex items-center gap-1.5 text-[14px] font-semibold text-ink-900">
              {health?.s3Configured ? (
                <CheckCircle2 className="w-4 h-4 text-success shrink-0" />
              ) : (
                <AlertTriangle className="w-4 h-4 text-warning shrink-0" />
              )}
              <span>{health?.s3Configured ? '已配置 S3 / OBS' : '未配置环境变量'}</span>
            </div>
            <div className="wb-meta wb-mono text-[12px] truncate" title={scanPrefix || todayPrefix}>
              当前前缀：{scanPrefix.trim() || `${todayPrefix}（默认当日）`}
            </div>
          </div>

          <div className="wb-hairline-cell p-4 space-y-1.5">
            <div className="wb-meta">旧平台基准源</div>
            <div className="flex items-center gap-1.5 text-[14px] font-semibold text-ink-900">
              {oldSourceMode === 'S3_PREFIX' ? (
                health?.s3Configured ? (
                  <CheckCircle2 className="w-4 h-4 text-success shrink-0" />
                ) : (
                  <AlertTriangle className="w-4 h-4 text-warning shrink-0" />
                )
              ) : health?.oldContractDirReady ? (
                <CheckCircle2 className="w-4 h-4 text-success shrink-0" />
              ) : (
                <AlertTriangle className="w-4 h-4 text-warning shrink-0" />
              )}
              <span>
                {oldSourceMode === 'S3_PREFIX'
                  ? 'S3 / OBS 前缀模式'
                  : health?.oldContractDirReady
                    ? '本地基准目录就绪'
                    : '本地目录未就绪'}
              </span>
            </div>
            <div
              className="wb-meta wb-mono text-[12px] truncate"
              title={oldScanPrefix || health?.oldContractDir || '默认配置路径'}
            >
              {oldSourceMode === 'S3_PREFIX'
                ? oldScanPrefix.trim() || '未填写旧平台前缀'
                : oldScanPrefix.trim() || health?.oldContractDir || '服务端默认目录'}
            </div>
          </div>

          <div className="wb-hairline-cell p-4 space-y-1.5">
            <div className="wb-meta">Oracle 索引与厂商目录</div>
            <div className="flex items-center gap-1.5 text-[14px] font-semibold text-ink-900">
              {health?.oracleConfigured && health?.oracleDriverAvailable ? (
                <CheckCircle2 className="w-4 h-4 text-success shrink-0" />
              ) : health?.pipelineMode === 'QINGCLOUD_LOCAL' ? (
                <CheckCircle2 className="w-4 h-4 text-success shrink-0" />
              ) : (
                <AlertTriangle className="w-4 h-4 text-warning shrink-0" />
              )}
              <span>
                {health?.oracleConfigured
                  ? health.oracleDriverAvailable
                    ? 'Oracle 已就绪'
                    : '缺少 Oracle 驱动'
                  : health?.pipelineMode === 'QINGCLOUD_LOCAL'
                    ? '本地模式（无需 Oracle）'
                    : 'Oracle 未配置'}
              </span>
            </div>
            <div className="wb-meta text-[12px] truncate">
              {health?.vendorPdfDirError
                ? `厂商目录异常：${health.vendorPdfDirError}`
                : health?.oracleMissingFields && health.oracleMissingFields.length > 0
                  ? `缺失项：${health.oracleMissingFields.join(', ')}`
                  : health?.vendorPdfDirReady
                    ? '厂商 PDF 挂载目录就绪'
                    : '按当前管线模式运行'}
            </div>
          </div>

          <div className="wb-hairline-cell p-4 space-y-1.5">
            <div className="wb-meta">批量跑批就绪度</div>
            <div className="flex items-center gap-1.5 text-[14px] font-semibold text-ink-900">
              {health?.batchReady ? (
                <CheckCircle2 className="w-4 h-4 text-success shrink-0" />
              ) : (
                <AlertTriangle className="w-4 h-4 text-warning shrink-0" />
              )}
              <span>{health?.batchReady ? '可立即执行批量任务' : '待完善数据源配置'}</span>
            </div>
            <div className="wb-meta wb-mono text-[12px]">
              并发 {health?.concurrency ?? '—'} · 模式 {health?.workerMode || 'standard'}
            </div>
          </div>
        </div>

        {/* Module 2: On-Demand Live Connection Test Results */}
        {(connError || connResult) && (
          <div className="wb-glass-well border border-border-subtle p-4 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-[13.5px] font-semibold text-ink-900">
                  数据源实测连通性结果
                </span>
                {connResult && (
                  <span className={`wb-badge ${connResult.ok ? 'wb-badge-success' : 'wb-badge-danger'}`}>
                    {connResult.ok ? '全部连通通过' : '存在连通异常'}
                  </span>
                )}
              </div>
              <button
                type="button"
                onClick={() => {
                  setConnResult(null);
                  setConnError(null);
                }}
                aria-label="收起连通性测试结果"
                className="wb-btn-secondary h-7 px-2 text-[12px] inline-flex items-center gap-1"
              >
                <X className="w-3.5 h-3.5" />
                <span>收起</span>
              </button>
            </div>

            {connError && <div className="text-[13px] text-danger">{connError}</div>}

            {connResult?.message && (
              <div className="text-[13px] text-ink-700">{connResult.message}</div>
            )}

            {checkItems.length > 0 && (
              <div className="grid grid-cols-1 md:grid-cols-3 gap-2.5">
                {checkItems.map(({ key, label, detail }) => (
                  <div
                    key={key}
                    className="bg-white/90 border border-border-subtle rounded-[3px] px-3.5 py-2.5 space-y-1"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-[13px] font-semibold text-ink-900">{label}</span>
                      {detail?.ok ? (
                        <CheckCircle2 className="w-4 h-4 text-success shrink-0" />
                      ) : (
                        <XCircle className="w-4 h-4 text-danger shrink-0" />
                      )}
                    </div>
                    <div className="text-[12.5px] text-ink-600 break-words">
                      {detail?.message || (detail?.ok ? '连接正常' : '连接失败')}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}
      </div>

      {/* Module 3: Scan Prefix & Baseline Source Configuration */}
      <div className="glass-panel rounded-none">
        <div className="px-6 sm:px-8 py-5 flex flex-wrap items-start justify-between gap-4 border-b border-border-subtle">
          <div className="space-y-1">
            <div className="flex flex-wrap items-center gap-2.5">
              <h3 className="wb-subtitle">扫描路径与基准源配置</h3>
              <span className="wb-badge wb-badge-brand">
                {oldSourceMode === 'S3_PREFIX' ? '基准源：S3 / OBS 前缀' : '基准源：本地基准目录'}
              </span>
              <span className="wb-badge">修改后点击底部保存生效</span>
            </div>
            <p className="wb-meta">
              配置批量跑批的新平台对象存储扫描前缀与旧平台基准文档来源；路径变更将同步应用于手动触发与定时调度任务。
            </p>
          </div>
        </div>

        <div className="divide-y divide-border-subtle">
          <div className="px-6 sm:px-8 py-4 flex flex-wrap items-start justify-between gap-4">
            <div className="space-y-0.5 max-w-xl">
              <div className="text-[14px] font-medium text-ink-900">
                新平台对象存储扫描前缀（scanPrefix）
              </div>
              <p className="wb-meta text-[12.5px]">
                留空时自动按当日日期拼接 <span className="wb-mono">{todayPrefix}</span>；填写指定路径后将固定扫描该前缀。
              </p>
              {scanPrefixInvalid && (
                <p className="text-[12.5px] text-danger font-medium">
                  禁止包含 .. 路径穿越字符，请修正后再保存。
                </p>
              )}
            </div>
            <input
              type="text"
              aria-label="新平台对象存储扫描前缀"
              value={scanPrefix}
              onChange={(e) => onChangeScanPrefix(e.target.value)}
              placeholder={`例如：${todayPrefix}（留空按当日自动扫描）`}
              className={`wb-input wb-mono h-9 w-full sm:w-[340px] px-3 text-[13px] ${
                scanPrefixInvalid ? 'border-danger-line text-danger' : ''
              }`}
            />
          </div>

          <div className="px-6 sm:px-8 py-4 flex flex-wrap items-center justify-between gap-4">
            <div className="space-y-0.5 max-w-xl">
              <div className="text-[14px] font-medium text-ink-900">旧平台基准文件读取模式</div>
              <p className="wb-meta text-[12.5px]">
                决定批量配对时旧版基准保单的读取通道：服务器本地挂载目录或对象存储指定前缀。
              </p>
            </div>
            <GlassRadioGroup
              ariaLabel="旧平台基准文件读取模式"
              value={oldSourceMode}
              onChange={(val) => onChangeOldSourceMode(val as 'LOCAL_DIR' | 'S3_PREFIX')}
              options={[
                { value: 'LOCAL_DIR', label: '本地基准目录' },
                { value: 'S3_PREFIX', label: 'S3 / OBS 前缀' },
              ]}
            />
          </div>

          <div className="px-6 sm:px-8 py-4 flex flex-wrap items-start justify-between gap-4">
            <div className="space-y-0.5 max-w-xl">
              <div className="text-[14px] font-medium text-ink-900">
                {oldSourceMode === 'S3_PREFIX'
                  ? '旧平台 S3 基准前缀（oldScanPrefix）'
                  : '旧平台本地子目录前缀（可选）'}
              </div>
              <p className="wb-meta text-[12.5px]">
                {oldSourceMode === 'S3_PREFIX'
                  ? '填写对象存储中旧版基准 PDF 所在前缀路径，禁止包含 .. 等路径穿越字符。'
                  : '留空时读取后端配置的默认本地基准目录，填写后将限定在该相对子目录下检索。'}
              </p>
              {oldScanPrefixInvalid && (
                <p className="text-[12.5px] text-danger font-medium">
                  禁止包含 .. 路径穿越字符，请修正后再保存。
                </p>
              )}
            </div>
            <input
              type="text"
              aria-label="旧平台基准扫描前缀"
              value={oldScanPrefix}
              onChange={(e) => onChangeOldScanPrefix(e.target.value)}
              placeholder={
                oldSourceMode === 'S3_PREFIX'
                  ? '例如：ppf/old/baseline/'
                  : '留空使用默认本地基准目录'
              }
              className={`wb-input wb-mono h-9 w-full sm:w-[340px] px-3 text-[13px] ${
                oldScanPrefixInvalid ? 'border-danger-line text-danger' : ''
              }`}
            />
          </div>
        </div>
      </div>
    </section>
  );
};

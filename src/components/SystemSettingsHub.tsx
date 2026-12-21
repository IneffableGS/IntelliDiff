import React, { useCallback, useEffect, useState } from 'react';
import {
  AlertCircle,
  CheckCircle2,
  Cpu,
  HardDrive,
  Loader2,
  RotateCcw,
  ShieldCheck,
  SlidersHorizontal,
  Sparkles,
  Trash2,
} from 'lucide-react';
import type { IgnoreRule } from '../types/contract';
import type { PlatformCapabilitiesResponse } from '../types/unifiedCompare';
import {
  apiJson,
  formatOperatorDisplay,
  getStoredAuthSession,
} from '../utils/api';
import {
  DEFAULT_COMPARE_PREFS,
  loadComparePrefs,
  saveComparePrefs,
  type CompareWorkbenchPrefs,
} from '../utils/compareWorkbenchPrefs';
import { CORE_FIELD_OPTIONS } from '../utils/coreFields';
import {
  SETTINGS_ALERTS_PATH,
  SETTINGS_AUDIT_PATH,
  SETTINGS_DATASOURCES_PATH,
  SETTINGS_DIAGNOSTICS_PATH,
  SETTINGS_RULES_PATH,
  TASKS_SCHEDULES_PATH,
} from '../workbenchRoutes';
import { CtaArrowButton } from './CtaArrowButton';
import { GlassRadioGroup } from './GlassRadioGroup';
import type { AlertSettings, LlmAssistSettings } from './WorkbenchSettingsPanel';

type HubAnchorId = 'overview' | 'ai' | 'lifecycle' | 'preferences' | 'security';

interface CleanupResult {
  dryRun?: boolean;
  retentionDays?: number;
  deletedFiles: number;
  deletedDirs: number;
  freedBytes: number;
  executedAt?: string;
}

interface SystemGovernanceStatus {
  adminTokenRequired: boolean;
  fileRetentionDays: number;
  cleanupScheduleEnabled: boolean;
  cleanupScheduleCron: string;
  lastCleanupResult: CleanupResult | null;
}

export interface SystemSettingsHubProps {
  focusFields: string[];
  ignoreRules: IgnoreRule[];
  scheduleEnabled: boolean;
  scheduleTime: string;
  scheduleIntervalMinutes: number;
  oldSourceMode: 'LOCAL_DIR' | 'S3_PREFIX';
  scanPrefix: string;
  oldScanPrefix: string;
  alerts: AlertSettings;
  llmAssist: LlmAssistSettings;
  onChangeLlmAssist: (next: LlmAssistSettings) => void;
  fileRetentionDays: number;
  onChangeFileRetentionDays: (days: number) => void;
  updatedAt?: string;
  capabilities?: PlatformCapabilitiesResponse;
  capabilitiesStatus?: 'loading' | 'live' | 'fallback_offline' | 'denied';
  onNavigatePath?: (path: string) => void;
  onOpenAuditLogs?: () => void;
}

const ANCHOR_ITEMS: Array<{ id: HubAnchorId; label: string; scope: string }> = [
  { id: 'overview', label: '配置枢纽', scope: '全局总览' },
  { id: 'ai', label: 'AI 辅助治理', scope: '服务端全局' },
  { id: 'lifecycle', label: '存储与清理', scope: '服务端全局' },
  { id: 'preferences', label: '工作台偏好', scope: '仅当前浏览器' },
  { id: 'security', label: '安全与合规', scope: '只读审计' },
];

const RETENTION_PRESETS = [
  { days: 0, label: '关闭自动清理' },
  { days: 7, label: '7 天' },
  { days: 30, label: '30 天' },
  { days: 90, label: '90 天' },
];

function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return '0 B';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  if (bytes < 1024 * 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
  return `${(bytes / (1024 * 1024 * 1024)).toFixed(2)} GB`;
}

function formatRoleLabel(role?: string): string {
  if (role === 'admin') return '系统管理员 (admin)';
  if (role === 'reviewer') return '复核专员 (reviewer)';
  if (role === 'viewer') return '只读访客 (viewer)';
  return role || '已认证用户';
}

export function SystemSettingsHub({
  focusFields,
  ignoreRules,
  scheduleEnabled,
  scheduleTime,
  scheduleIntervalMinutes,
  oldSourceMode,
  scanPrefix,
  oldScanPrefix,
  alerts,
  llmAssist,
  onChangeLlmAssist,
  fileRetentionDays,
  onChangeFileRetentionDays,
  updatedAt,
  capabilities,
  capabilitiesStatus,
  onNavigatePath,
  onOpenAuditLogs,
}: SystemSettingsHubProps) {
  const [activeAnchor, setActiveAnchor] = useState<HubAnchorId>('overview');

  // System governance / cleanup status from GET /api/v1/system/status
  const [govStatus, setGovStatus] = useState<SystemGovernanceStatus | null>(null);
  const [govLoading, setGovLoading] = useState(true);
  const [cleanupBusy, setCleanupBusy] = useState<'dry' | 'run' | null>(null);
  const [confirmCleanup, setConfirmCleanup] = useState(false);
  const [cleanupPreview, setCleanupPreview] = useState<CleanupResult | null>(null);
  const [cleanupNotice, setCleanupNotice] = useState<string | null>(null);
  const [cleanupError, setCleanupError] = useState<string | null>(null);

  // Local browser workbench preferences (VS Code User-scope equivalent)
  const [prefs, setPrefs] = useState<CompareWorkbenchPrefs>(() => loadComparePrefs());
  const [prefsNotice, setPrefsNotice] = useState<string | null>(null);

  const authSession = getStoredAuthSession();
  const operatorLabel = formatOperatorDisplay();

  const loadGovernanceStatus = useCallback(async () => {
    setGovLoading(true);
    try {
      const { response, data } = await apiJson<{
        data?: SystemGovernanceStatus;
      }>('/api/v1/system/status');
      if (response.ok && data?.data) {
        setGovStatus(data.data);
      }
    } catch {
      // Non-blocking: fall back to local defaults
    } finally {
      setGovLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadGovernanceStatus();
  }, [loadGovernanceStatus]);

  const navigateTo = (path: string) => {
    if (onNavigatePath) {
      onNavigatePath(path);
      return;
    }
    if (typeof window !== 'undefined') {
      window.history.pushState({ path }, '', path);
      window.dispatchEvent(new PopStateEvent('popstate'));
      window.scrollTo({ top: 0, behavior: 'auto' });
    }
  };

  const jumpToSection = (id: HubAnchorId) => {
    setActiveAnchor(id);
    const el = document.getElementById(`sys-hub-${id}`);
    if (el) {
      el.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }
  };

  const updatePrefs = (patch: Partial<CompareWorkbenchPrefs>) => {
    setPrefs((prev) => {
      const next = { ...prev, ...patch };
      saveComparePrefs(next);
      return next;
    });
    setPrefsNotice('工作台默认偏好已实时保存至当前浏览器。');
  };

  const resetPrefs = () => {
    const next = { ...DEFAULT_COMPARE_PREFS };
    setPrefs(next);
    saveComparePrefs(next);
    setPrefsNotice('已恢复全部 5 类格式工作台出厂默认参数。');
  };

  const runFileCleanup = async (dryRun: boolean) => {
    if (cleanupBusy) return;
    if (fileRetentionDays <= 0) {
      setCleanupError('当前保留天数为 0（已关闭清理），请先设置大于 0 的保留天数后再试算或执行。');
      return;
    }
    setCleanupBusy(dryRun ? 'dry' : 'run');
    setCleanupError(null);
    setCleanupNotice(null);
    try {
      const { response, data } = await apiJson<{
        data?: { result?: CleanupResult };
        error?: { message?: string };
      }>('/api/v1/system/file-cleanups', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          retentionDays: fileRetentionDays,
          dryRun,
        }),
      });
      if (!response.ok || !data?.data?.result) {
        setCleanupError(data?.error?.message || (dryRun ? '预演试算失败' : '执行清理失败'));
        return;
      }
      const res = data.data.result;
      if (dryRun) {
        setCleanupPreview(res);
        setCleanupNotice(
          `预演完成：按 ${fileRetentionDays} 天留存策略，预计清理 ${res.deletedFiles} 个文件、${res.deletedDirs} 个目录，释放 ${formatBytes(res.freedBytes)}。`
        );
      } else {
        setCleanupPreview(null);
        setConfirmCleanup(false);
        setCleanupNotice(
          `清理完成：已删除 ${res.deletedFiles} 个过期文件与 ${res.deletedDirs} 个空目录，释放 ${formatBytes(res.freedBytes)}，已写入操作审计。`
        );
        void loadGovernanceStatus();
      }
    } catch (err) {
      setCleanupError(err instanceof Error ? err.message : '请求失败，请检查后端服务状态');
    } finally {
      setCleanupBusy(null);
    }
  };

  // Live summaries for the 6 dedicated sub-module hub cells (Zero duplicated forms!)
  const enabledRulesCount = ignoreRules.filter((r) => r.enabled).length;
  const activeEngineCount = capabilities?.activeFormats
    ? capabilities.activeFormats.filter((f) => f.active).length
    : null;
  const totalEngineCount = capabilities?.activeFormats
    ? capabilities.activeFormats.length + (capabilities.plannedFormats?.length ?? 0)
    : null;

  const hubModules = [
    {
      id: 'rules',
      title: '核验规则',
      path: SETTINGS_RULES_PATH,
      statusBadge: `字段 ${focusFields.length}/${CORE_FIELD_OPTIONS.length}`,
      badgeTone: 'wb-badge-brand',
      summary: `已启用 ${enabledRulesCount} / ${ignoreRules.length} 条忽略白名单 · 11 类 Fail-Closed 硬护栏生效`,
    },
    {
      id: 'datasources',
      title: '数据源管理',
      path: SETTINGS_DATASOURCES_PATH,
      statusBadge: oldSourceMode === 'S3_PREFIX' ? 'S3 对象存储' : '本地基准目录',
      badgeTone: '',
      summary: scanPrefix
        ? `新单扫描前缀：${scanPrefix}${oldScanPrefix ? ` · 基准：${oldScanPrefix}` : ''}`
        : '默认按日扫描对象存储前缀，基准源保持原位只读',
    },
    {
      id: 'schedules',
      title: '定时调度',
      path: TASKS_SCHEDULES_PATH,
      statusBadge: scheduleEnabled ? '定时已开启' : '定时已暂停',
      badgeTone: scheduleEnabled ? 'wb-badge-brand' : '',
      summary: scheduleEnabled
        ? (() => {
            const slots = (scheduleTime || '11:30,16:30')
              .replace(/，/g, ',')
              .split(',')
              .map((s) => s.trim())
              .filter(Boolean);
            if (slots.length > 1) {
              return `每日 ${slots.join('、')} 自动执行（共 ${slots.length} 次）`;
            }
            return scheduleIntervalMinutes >= 1440
              ? `每日 ${slots[0] || '11:30'} 自动执行一次`
              : `每日 ${slots[0] || '11:30'} 起，每 ${scheduleIntervalMinutes} 分钟自动扫描批次`;
          })()
        : '当前仅通过批量任务页手动触发跑批',
    },
    {
      id: 'alerts',
      title: '告警与通知',
      path: SETTINGS_ALERTS_PATH,
      statusBadge: alerts.enabled ? `已启用 · ${alerts.recipients.length} 人` : '未启用',
      badgeTone: alerts.enabled ? 'wb-badge-brand' : '',
      summary: alerts.smtpHost
        ? `SMTP：${alerts.smtpHost}:${alerts.smtpPort} · 待配对阈值 ${alerts.pairingWaitingThreshold}`
        : '尚未配置 SMTP 邮件通道与值班收件人',
    },
    {
      id: 'diagnostics',
      title: '系统诊断',
      path: SETTINGS_DIAGNOSTICS_PATH,
      statusBadge:
        capabilitiesStatus === 'live'
          ? '引擎在线'
          : capabilitiesStatus === 'loading'
            ? '探测中'
            : '待检查',
      badgeTone: capabilitiesStatus === 'live' ? 'wb-badge-success' : '',
      summary:
        activeEngineCount !== null && totalEngineCount !== null
          ? `${activeEngineCount} / ${totalEngineCount} 对比引擎契约就绪 · AI 矩阵连通性实时探测`
          : '实时探测 6 大活跃对比引擎能力契约与 AI 矩阵模型连通性',
    },
    {
      id: 'audit',
      title: '操作审计',
      path: SETTINGS_AUDIT_PATH,
      statusBadge: '不可篡改轨迹',
      badgeTone: '',
      summary: '记录核验归档、白名单变更、批量跑批、文件清理与系统配置修改',
    },
  ];

  return (
    <div className="space-y-6">
      {/* Mobile / Tablet horizontal anchor switcher */}
      <div className="lg:hidden overflow-x-auto pb-1">
        <GlassRadioGroup
          ariaLabel="系统设置分区导航"
          value={activeAnchor}
          onChange={(v) => jumpToSection(v as HubAnchorId)}
          options={ANCHOR_ITEMS.map((item) => ({ value: item.id, label: item.label }))}
        />
      </div>

      {/* Desktop 2-Column Linear / Vercel Settings Layout: Left Sticky Anchor + Right Focused Panels */}
      <div className="grid grid-cols-1 lg:grid-cols-[210px_minmax(0,1fr)] gap-7 items-start">
        <aside className="hidden lg:block sticky top-28 space-y-2" aria-label="系统设置目录">
          <div className="glass-panel rounded-none p-2 space-y-1">
            {ANCHOR_ITEMS.map((item) => {
              const active = activeAnchor === item.id;
              return (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => jumpToSection(item.id)}
                  className={`w-full text-left px-3 py-2.5 transition-colors flex items-center justify-between gap-2 ${
                    active
                      ? 'bg-brand-50/90 text-brand-700 font-semibold border-l-2 border-brand-600'
                      : 'text-ink-700 hover:bg-surface-0/50 hover:text-ink-900 border-l-2 border-transparent'
                  }`}
                >
                  <span className="text-[13.5px]">{item.label}</span>
                  <span className="text-[12px] text-ink-400 font-normal">{item.scope}</span>
                </button>
              );
            })}
          </div>
          <div className="wb-glass-well px-3.5 py-3 space-y-1">
            <div className="text-[12px] font-medium text-ink-800">单一事实来源</div>
            <p className="text-[12px] text-ink-500 leading-[1.55]">
              核验规则、数据源、调度与告警已独立至对应专页，本页仅治理全局引擎、存储生命周期与个人偏好。
            </p>
          </div>
        </aside>

        <div className="space-y-8 min-w-0">
          {/* 1. Settings Hub Overview (Stripe / Vercel style: live read-only status + deep links, ZERO duplicated forms) */}
          <section
            id="sys-hub-overview"
            className="glass-panel rounded-none scroll-mt-28"
            aria-label="专项配置枢纽"
          >
            <div className="px-6 sm:px-7 py-5 flex flex-wrap items-start justify-between gap-3 border-b border-border-subtle">
              <div className="space-y-1">
                <div className="flex flex-wrap items-center gap-2.5">
                  <h3 className="wb-subtitle">专项配置枢纽</h3>
                  <span className="wb-badge">6 个独立治理专页</span>
                </div>
                <p className="wb-meta">
                  实时汇总各业务域配置状态；点击直达对应专页进行编辑，避免多处重复配置导致口径冲突。
                </p>
              </div>
              {updatedAt && (
                <span className="wb-meta wb-num text-[12px] text-ink-500 pt-1">
                  最近同步：{updatedAt.replace('T', ' ').slice(0, 19)}
                </span>
              )}
            </div>

            <div className="wb-hairline-grid grid-cols-1 md:grid-cols-2">
              {hubModules.map((mod) => (
                <div
                  key={mod.id}
                  className="wb-hairline-cell px-5 sm:px-6 py-4 flex flex-col justify-between gap-3"
                >
                  <div className="space-y-1.5">
                    <div className="flex items-center justify-between gap-2">
                      <span className="wb-card-title text-[15px] text-ink-900">{mod.title}</span>
                      <span className={`wb-badge ${mod.badgeTone}`}>{mod.statusBadge}</span>
                    </div>
                    <p className="wb-meta text-[13px] leading-[1.55]">{mod.summary}</p>
                  </div>
                  <div className="flex justify-end pt-1">
                    <CtaArrowButton
                      label={mod.id === 'audit' ? '查看日志' : '前往配置'}
                      onClick={() => {
                        if (mod.id === 'audit' && onOpenAuditLogs) {
                          onOpenAuditLogs();
                        } else {
                          navigateTo(mod.path);
                        }
                      }}
                    />
                  </div>
                </div>
              ))}
            </div>
          </section>

          {/* 2. AI Assist & Guardrail Governance (Unique to /settings, backed by llmAssist) */}
          <section
            id="sys-hub-ai"
            className="glass-panel rounded-none scroll-mt-28"
            aria-label="AI 辅助与推理护栏"
          >
            <div className="px-6 sm:px-7 py-5 flex flex-wrap items-start justify-between gap-4 border-b border-border-subtle">
              <div className="space-y-1.5">
                <div className="flex flex-wrap items-center gap-2.5">
                  <h3 className="wb-subtitle">AI 辅助与推理护栏</h3>
                  <span className={`wb-badge ${llmAssist.enabled ? 'wb-badge-brand' : ''}`}>
                    {llmAssist.enabled ? '全局默认开启' : '已全局关闭'}
                  </span>
                  <span className="wb-badge">服务端全局 · 需底部保存</span>
                </div>
                <p className="wb-meta">
                  控制全局 AI 语义兜底与批量核验辅助分析的调用预算与并发限流；严格遵循 Deterministic-First，AI 仅提供只读建议，绝不降级或覆盖确定性高风险差异。
                </p>
              </div>
              <button
                type="button"
                role="switch"
                aria-checked={llmAssist.enabled}
                onClick={() => onChangeLlmAssist({ ...llmAssist, enabled: !llmAssist.enabled })}
                className={`wb-switch shrink-0 ${llmAssist.enabled ? 'is-on' : ''}`}
              >
                <span className="wb-switch-knob" aria-hidden="true" />
                <span>{llmAssist.enabled ? '已启用' : '已关闭'}</span>
              </button>
            </div>

            {/* Linear-style horizontal split setting rows */}
            <div className="divide-y divide-border-subtle">
              <div className="px-6 sm:px-7 py-4 flex flex-wrap items-center justify-between gap-4">
                <div className="space-y-0.5 max-w-xl">
                  <div className="text-[14px] font-medium text-ink-900">单次模型调用超时</div>
                  <p className="wb-meta text-[12.5px]">
                    单次 AI 辅助推理请求的最大等待时长（1–120 秒），超时后自动回退至确定性规则结果。
                  </p>
                </div>
                <div className="flex items-center gap-2 shrink-0">
                  <input
                    type="number"
                    aria-label="单次调用超时秒数"
                    min={1}
                    max={120}
                    value={llmAssist.timeoutSeconds}
                    onChange={(e) =>
                      onChangeLlmAssist({
                        ...llmAssist,
                        timeoutSeconds: Math.max(1, Math.min(120, Number(e.target.value) || 30)),
                      })
                    }
                    className="wb-input wb-num h-9 w-[96px] px-3 text-[13.5px]"
                  />
                  <span className="wb-meta text-[13px]">秒</span>
                </div>
              </div>

              <div className="px-6 sm:px-7 py-4 flex flex-wrap items-center justify-between gap-4">
                <div className="space-y-0.5 max-w-xl">
                  <div className="text-[14px] font-medium text-ink-900">核心矩阵辅助行数上限</div>
                  <p className="wb-meta text-[12.5px]">
                    单批次提交给 AI 进行语义复核的最大差异行数（1–50 行），避免大文档触发长尾延迟。
                  </p>
                </div>
                <div className="flex items-center gap-2 shrink-0">
                  <input
                    type="number"
                    aria-label="核心矩阵行数上限"
                    min={1}
                    max={50}
                    value={llmAssist.maxBatchSize}
                    onChange={(e) =>
                      onChangeLlmAssist({
                        ...llmAssist,
                        maxBatchSize: Math.max(1, Math.min(50, Number(e.target.value) || 12)),
                      })
                    }
                    className="wb-input wb-num h-9 w-[96px] px-3 text-[13.5px]"
                  />
                  <span className="wb-meta text-[13px]">行</span>
                </div>
              </div>

              <div className="px-6 sm:px-7 py-4 flex flex-wrap items-center justify-between gap-4">
                <div className="space-y-0.5 max-w-xl">
                  <div className="text-[14px] font-medium text-ink-900">并发度与重试策略</div>
                  <p className="wb-meta text-[12.5px]">
                    限制后端并发调用数（1–8）与瞬态错误自动重试次数（0–3），保护内网推理网关稳定性。
                  </p>
                </div>
                <div className="flex flex-wrap items-center gap-3 shrink-0">
                  <label className="flex items-center gap-1.5 wb-meta text-[12.5px]">
                    <span>并发</span>
                    <input
                      type="number"
                      aria-label="最大并发数"
                      min={1}
                      max={8}
                      value={llmAssist.maxConcurrency}
                      onChange={(e) =>
                        onChangeLlmAssist({
                          ...llmAssist,
                          maxConcurrency: Math.max(1, Math.min(8, Number(e.target.value) || 2)),
                        })
                      }
                      className="wb-input wb-num h-9 w-[72px] px-2.5 text-[13.5px]"
                    />
                  </label>
                  <label className="flex items-center gap-1.5 wb-meta text-[12.5px]">
                    <span>重试</span>
                    <input
                      type="number"
                      aria-label="最大重试次数"
                      min={0}
                      max={3}
                      value={llmAssist.maxRetries}
                      onChange={(e) =>
                        onChangeLlmAssist({
                          ...llmAssist,
                          maxRetries: Math.max(0, Math.min(3, Number(e.target.value) || 0)),
                        })
                      }
                      className="wb-input wb-num h-9 w-[72px] px-2.5 text-[13.5px]"
                    />
                  </label>
                </div>
              </div>

              <div className="px-6 sm:px-7 py-4 flex flex-wrap items-center justify-between gap-4">
                <div className="space-y-0.5 max-w-xl">
                  <div className="text-[14px] font-medium text-ink-900">单次 Token 预算上限</div>
                  <p className="wb-meta text-[12.5px]">
                    约束单次比对上下文输入输出预算（1,000–32,000 Tokens），控制内网算力开销。
                  </p>
                </div>
                <div className="flex items-center gap-2 shrink-0">
                  <input
                    type="number"
                    aria-label="单次 Token 预算"
                    min={1000}
                    max={32000}
                    step={500}
                    value={llmAssist.tokenBudget}
                    onChange={(e) =>
                      onChangeLlmAssist({
                        ...llmAssist,
                        tokenBudget: Math.max(1000, Math.min(32000, Number(e.target.value) || 6000)),
                      })
                    }
                    className="wb-input wb-num h-9 w-[112px] px-3 text-[13.5px]"
                  />
                  <span className="wb-meta text-[13px]">Tokens</span>
                </div>
              </div>

              {/* Read-only Hard Compliance Locks */}
              <div className="px-6 sm:px-7 py-4 bg-surface-1/40 flex flex-wrap items-center justify-between gap-3">
                <div className="flex items-center gap-2 text-[13px] text-ink-700">
                  <Cpu className="w-4 h-4 text-brand-600 shrink-0" />
                  <span>合规硬锁：缺失字段补抽已暂停 · 外部公网模型严格禁止（仅限内网网关）</span>
                </div>
                <span className="wb-badge wb-badge-success">合规锁生效</span>
              </div>
            </div>
          </section>

          {/* 3. Storage Lifecycle & Local Cache Cleanup (Real backend APIs previously invisible!) */}
          <section
            id="sys-hub-lifecycle"
            className="glass-panel rounded-none scroll-mt-28"
            aria-label="存储生命周期与缓存清理"
          >
            <div className="px-6 sm:px-7 py-5 flex flex-wrap items-start justify-between gap-4 border-b border-border-subtle">
              <div className="space-y-1.5">
                <div className="flex flex-wrap items-center gap-2.5">
                  <h3 className="wb-subtitle">存储生命周期与缓存清理</h3>
                  <span className={`wb-badge ${fileRetentionDays > 0 ? 'wb-badge-brand' : ''}`}>
                    {fileRetentionDays > 0 ? `自动留存 ${fileRetentionDays} 天` : '自动清理已关闭'}
                  </span>
                  <span className="wb-badge">服务端全局 · 需底部保存</span>
                </div>
                <p className="wb-meta">
                  治理本地临时上传原件与跑批缓存目录的过期回收策略；已归档至验收台账的固化证据不受影响。
                </p>
              </div>
              {govStatus && (
                <span className="wb-meta wb-mono text-[12px] text-ink-500 pt-1">
                  定时清理：{govStatus.cleanupScheduleEnabled ? `每日 03:30 (${govStatus.cleanupScheduleCron})` : '未启用'}
                </span>
              )}
            </div>

            <div className="divide-y divide-border-subtle">
              <div className="px-6 sm:px-7 py-4 flex flex-wrap items-center justify-between gap-4">
                <div className="space-y-1 max-w-xl">
                  <div className="text-[14px] font-medium text-ink-900">本地原件与缓存保留天数</div>
                  <p className="wb-meta text-[12.5px]">
                    超过该天数的本地临时原件将在每日凌晨 03:30 自动清理；设为 <span className="wb-mono">0</span> 表示关闭自动清理。
                  </p>
                  <div className="flex flex-wrap gap-1.5 pt-1">
                    {RETENTION_PRESETS.map((preset) => (
                      <button
                        key={preset.days}
                        type="button"
                        onClick={() => {
                          onChangeFileRetentionDays(preset.days);
                          setCleanupPreview(null);
                          setConfirmCleanup(false);
                        }}
                        className={`wb-btn-secondary h-7 px-2.5 text-[12px] ${
                          fileRetentionDays === preset.days ? 'border-brand-600 text-brand-700 bg-brand-50/70' : ''
                        }`}
                      >
                        {preset.label}
                      </button>
                    ))}
                  </div>
                </div>
                <div className="flex items-center gap-2 shrink-0">
                  <input
                    type="number"
                    aria-label="本地原件保留天数"
                    min={0}
                    max={365}
                    value={fileRetentionDays}
                    onChange={(e) => {
                      const val = Math.max(0, Math.min(365, Math.round(Number(e.target.value) || 0)));
                      onChangeFileRetentionDays(val);
                      setCleanupPreview(null);
                      setConfirmCleanup(false);
                    }}
                    className="wb-input wb-num h-9 w-[96px] px-3 text-[13.5px]"
                  />
                  <span className="wb-meta text-[13px]">天（0–365）</span>
                </div>
              </div>

              {/* Manual Dry-Run & Cleanup Action Row */}
              <div className="px-6 sm:px-7 py-4 space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div className="space-y-0.5">
                    <div className="text-[14px] font-medium text-ink-900 flex items-center gap-2">
                      <HardDrive className="w-4 h-4 text-ink-500" />
                      <span>手动预演与即时清理</span>
                    </div>
                    <p className="wb-meta text-[12.5px]">
                      建议先执行「预演试算」确认待清理规模，确认无误后再执行真实清理（即时生效并写入审计日志）。
                    </p>
                  </div>
                  <div className="flex flex-wrap items-center gap-2 shrink-0">
                    <button
                      type="button"
                      className="wb-btn-secondary h-9 px-3.5 text-[13px]"
                      disabled={cleanupBusy !== null || fileRetentionDays <= 0}
                      onClick={() => void runFileCleanup(true)}
                    >
                      {cleanupBusy === 'dry' && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
                      <span>预演试算</span>
                    </button>

                    {!confirmCleanup ? (
                      <button
                        type="button"
                        className="wb-btn-secondary h-9 px-3.5 text-[13px] text-danger border-danger-line hover:bg-danger-soft/70"
                        disabled={cleanupBusy !== null || fileRetentionDays <= 0}
                        onClick={() => setConfirmCleanup(true)}
                      >
                        <Trash2 className="w-3.5 h-3.5" />
                        <span>立即清理过期文件</span>
                      </button>
                    ) : (
                      <div className="flex items-center gap-2 px-3 py-1 border border-danger-line bg-danger-soft/70">
                        <span className="text-[12.5px] font-medium text-danger">
                          确认清理 &gt;{fileRetentionDays} 天文件？
                        </span>
                        <button
                          type="button"
                          className="wb-btn-primary h-7 px-2.5 text-[12px] bg-danger hover:bg-danger/90 border-danger"
                          disabled={cleanupBusy !== null}
                          onClick={() => void runFileCleanup(false)}
                        >
                          {cleanupBusy === 'run' ? '清理中…' : '确认清理'}
                        </button>
                        <button
                          type="button"
                          className="wb-btn-ghost h-7 px-2 text-[12px]"
                          disabled={cleanupBusy !== null}
                          onClick={() => setConfirmCleanup(false)}
                        >
                          取消
                        </button>
                      </div>
                    )}
                  </div>
                </div>

                {cleanupError && (
                  <div
                    role="alert"
                    className="px-3.5 py-2.5 border border-danger-line bg-danger-soft/80 text-[13px] text-danger flex items-center gap-2"
                  >
                    <AlertCircle className="w-4 h-4 shrink-0" />
                    <span>{cleanupError}</span>
                  </div>
                )}

                {cleanupNotice && (
                  <div
                    role="status"
                    className="px-3.5 py-2.5 border border-success-line bg-success-soft/80 text-[13px] text-success flex items-center gap-2"
                  >
                    <CheckCircle2 className="w-4 h-4 shrink-0" />
                    <span>{cleanupNotice}</span>
                  </div>
                )}

                {(cleanupPreview || govStatus?.lastCleanupResult) && (
                  <div className="wb-glass-well px-4 py-2.5 flex flex-wrap items-center justify-between gap-2 text-[12.5px] text-ink-600">
                    {cleanupPreview ? (
                      <span className="wb-num">
                        本次预演：待删文件 {cleanupPreview.deletedFiles} 个 · 目录 {cleanupPreview.deletedDirs} 个 · 预计释放 {formatBytes(cleanupPreview.freedBytes)}
                      </span>
                    ) : govStatus?.lastCleanupResult ? (
                      <span className="wb-num">
                        最近一次清理：删除 {govStatus.lastCleanupResult.deletedFiles} 个文件 · {govStatus.lastCleanupResult.deletedDirs} 个目录 · 释放 {formatBytes(govStatus.lastCleanupResult.freedBytes)}
                      </span>
                    ) : null}
                    {govLoading && <span className="wb-meta text-[12px]">刷新中…</span>}
                  </div>
                )}
              </div>
            </div>
          </section>

          {/* 4. Personal Workbench Default Preferences (Local Browser Scope - Instant Save) */}
          <section
            id="sys-hub-preferences"
            className="glass-panel rounded-none scroll-mt-28"
            aria-label="工作台默认偏好"
          >
            <div className="px-6 sm:px-7 py-5 flex flex-wrap items-start justify-between gap-4 border-b border-border-subtle">
              <div className="space-y-1.5">
                <div className="flex flex-wrap items-center gap-2.5">
                  <h3 className="wb-subtitle">工作台默认偏好</h3>
                  <span className="wb-badge wb-badge-brand">仅当前浏览器 · 即时生效</span>
                </div>
                <p className="wb-meta">
                  统一管理文本、代码、图片、Markdown 与结构化数据工作台的默认比对模式，不影响其他同事或后端批量跑批配置。
                </p>
              </div>
              <button
                type="button"
                onClick={resetPrefs}
                className="wb-btn-secondary h-9 px-3 text-[13px] shrink-0"
              >
                <RotateCcw className="w-3.5 h-3.5" />
                <span>恢复出厂默认</span>
              </button>
            </div>

            {prefsNotice && (
              <div
                role="status"
                className="mx-6 sm:mx-7 mt-4 px-3.5 py-2 border border-success-line bg-success-soft/80 text-[12.5px] text-success flex items-center gap-2"
              >
                <Sparkles className="w-3.5 h-3.5 shrink-0" />
                <span>{prefsNotice}</span>
              </div>
            )}

            <div className="divide-y divide-border-subtle">
              <div className="px-6 sm:px-7 py-4 flex flex-wrap items-center justify-between gap-4">
                <div className="space-y-0.5">
                  <div className="text-[14px] font-medium text-ink-900">纯文本默认比对模式</div>
                  <p className="wb-meta text-[12.5px]">新建纯文本对比时的默认分词与空白处理策略。</p>
                </div>
                <select
                  aria-label="纯文本默认比对模式"
                  value={prefs.textMode}
                  onChange={(e) =>
                    updatePrefs({ textMode: e.target.value as CompareWorkbenchPrefs['textMode'] })
                  }
                  className="wb-input h-9 px-3 pr-8 text-[13.5px] min-w-[180px]"
                >
                  <option value="strict">严格逐字</option>
                  <option value="normalized">标准化（忽略多余空白）</option>
                  <option value="paragraph">条款段落重排识别</option>
                </select>
              </div>

              <div className="px-6 sm:px-7 py-4 flex flex-wrap items-center justify-between gap-4">
                <div className="space-y-0.5">
                  <div className="text-[14px] font-medium text-ink-900">代码对比默认模式</div>
                  <p className="wb-meta text-[12.5px]">控制是否启用 AST 语义结构分析或忽略注释/格式变更。</p>
                </div>
                <select
                  aria-label="代码对比默认模式"
                  value={prefs.codeMode}
                  onChange={(e) =>
                    updatePrefs({ codeMode: e.target.value as CompareWorkbenchPrefs['codeMode'] })
                  }
                  className="wb-input h-9 px-3 pr-8 text-[13.5px] min-w-[180px]"
                >
                  <option value="ast_structural">AST 语义结构审查</option>
                  <option value="standard">标准逐行对比</option>
                  <option value="ignore_comments">忽略注释变更</option>
                  <option value="ignore_format">忽略缩进与格式</option>
                </select>
              </div>

              <div className="px-6 sm:px-7 py-4 flex flex-wrap items-center justify-between gap-4">
                <div className="space-y-0.5">
                  <div className="text-[14px] font-medium text-ink-900">图片默认核对模式与像素容差</div>
                  <p className="wb-meta text-[12.5px]">视觉内容巡检可过滤轻微压缩噪点，严格像素用于零容差校验。</p>
                </div>
                <div className="flex flex-wrap items-center gap-2.5">
                  <select
                    aria-label="图片默认核对模式"
                    value={prefs.imageMode}
                    onChange={(e) =>
                      updatePrefs({ imageMode: e.target.value as CompareWorkbenchPrefs['imageMode'] })
                    }
                    className="wb-input h-9 px-3 pr-8 text-[13.5px]"
                  >
                    <option value="visual_content">视觉内容巡检</option>
                    <option value="strict_pixel">严格像素核对</option>
                    <option value="aligned_visual">自动对齐视觉对比</option>
                    <option value="ocr_text">OCR 文字层对比</option>
                  </select>
                  <label className="flex items-center gap-1.5 wb-meta text-[12.5px]">
                    <span>阈值</span>
                    <input
                      type="number"
                      aria-label="图片像素容差阈值"
                      min={0}
                      max={64}
                      value={prefs.pixelThreshold}
                      onChange={(e) =>
                        updatePrefs({
                          pixelThreshold: Math.max(0, Math.min(64, Number(e.target.value) || 0)),
                        })
                      }
                      className="wb-input wb-num h-9 w-[72px] px-2.5 text-[13.5px]"
                    />
                  </label>
                </div>
              </div>

              <div className="px-6 sm:px-7 py-4 flex flex-wrap items-center justify-between gap-4">
                <div className="space-y-0.5">
                  <div className="text-[14px] font-medium text-ink-900">Markdown 与结构化数据默认策略</div>
                  <p className="wb-meta text-[12.5px]">设置 Markdown 核验深度及 JSON/YAML 键序忽略开关。</p>
                </div>
                <div className="flex flex-wrap items-center gap-3">
                  <select
                    aria-label="Markdown 默认模式"
                    value={prefs.mdMode}
                    onChange={(e) =>
                      updatePrefs({ mdMode: e.target.value as CompareWorkbenchPrefs['mdMode'] })
                    }
                    className="wb-input h-9 px-3 pr-8 text-[13.5px]"
                  >
                    <option value="comprehensive">Markdown 三层全量核验</option>
                    <option value="structural">仅结构与标题树</option>
                    <option value="source_only">仅源码逐行</option>
                    <option value="rendered">安全渲染态</option>
                  </select>
                  <button
                    type="button"
                    role="switch"
                    aria-checked={prefs.ignoreKeyOrder}
                    onClick={() => updatePrefs({ ignoreKeyOrder: !prefs.ignoreKeyOrder })}
                    className={`wb-switch ${prefs.ignoreKeyOrder ? 'is-on' : ''}`}
                  >
                    <span className="wb-switch-knob" aria-hidden="true" />
                    <span>JSON 忽略键序</span>
                  </button>
                </div>
              </div>
            </div>
          </section>

          {/* 5. Security, Access & Compliance Snapshot */}
          <section
            id="sys-hub-security"
            className="glass-panel rounded-none scroll-mt-28"
            aria-label="安全与合规概览"
          >
            <div className="px-6 sm:px-7 py-5 flex flex-wrap items-center justify-between gap-3 border-b border-border-subtle">
              <div className="space-y-1">
                <h3 className="wb-subtitle">安全与访问合规</h3>
                <p className="wb-meta">
                  只读展示当前会话身份、凭证加密机制与操作审计状态；敏感密钥仅服务端 AEAD 加密存储，永不回显明文。
                </p>
              </div>
              <CtaArrowButton
                label="查看完整操作审计"
                onClick={() => {
                  if (onOpenAuditLogs) onOpenAuditLogs();
                  else navigateTo(SETTINGS_AUDIT_PATH);
                }}
              />
            </div>

            <div className="wb-hairline-grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4">
              <div className="wb-hairline-cell px-5 py-4 space-y-1">
                <div className="wb-meta">当前操作员</div>
                <div className="text-[14.5px] font-semibold text-ink-900 truncate" title={operatorLabel}>
                  {operatorLabel}
                </div>
                <div className="wb-meta text-[12px]">{formatRoleLabel(authSession?.role)}</div>
              </div>

              <div className="wb-hairline-cell px-5 py-4 space-y-1">
                <div className="wb-meta">会话与凭据防护</div>
                <div className="text-[14.5px] font-semibold text-ink-900 flex items-center gap-1.5">
                  <ShieldCheck className="w-4 h-4 text-success shrink-0" />
                  <span>HttpOnly + CSRF</span>
                </div>
                <div className="wb-meta text-[12px]">禁止本地持久化明文令牌</div>
              </div>

              <div className="wb-hairline-cell px-5 py-4 space-y-1">
                <div className="wb-meta">管理员写口令校验</div>
                <div className="text-[14.5px] font-semibold text-ink-900">
                  {govStatus?.adminTokenRequired ? '已启用强校验' : 'RBAC 角色鉴权'}
                </div>
                <div className="wb-meta text-[12px]">仅 admin 角色可写入全局配置</div>
              </div>

              <div className="wb-hairline-cell px-5 py-4 space-y-1">
                <div className="wb-meta">SMTP 密钥存储</div>
                <div className="text-[14.5px] font-semibold text-ink-900 flex items-center gap-1.5">
                  <SlidersHorizontal className="w-4 h-4 text-brand-600 shrink-0" />
                  <span>{alerts.smtpPasswordSet ? '已加密保存' : '未配置密钥'}</span>
                </div>
                <div className="wb-meta text-[12px]">服务端脱敏，前端零回显</div>
              </div>
            </div>
          </section>
        </div>
      </div>
    </div>
  );
}

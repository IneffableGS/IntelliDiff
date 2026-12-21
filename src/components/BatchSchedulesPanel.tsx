import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Activity,
  AlertCircle,
  CheckCircle2,
  Clock,
  Loader2,
  Plus,
  RefreshCw,
  Server,
  ShieldCheck,
  X,
} from 'lucide-react';
import type { BatchHealth, BatchJob } from '../types/batch';
import { apiJson } from '../utils/api';
import {
  BATCH_STATUS_LABELS,
  formatBatchJobDisplayName,
} from '../utils/displayNaming';
import { SETTINGS_DATASOURCES_PATH } from '../workbenchRoutes';
import { CtaArrowButton } from './CtaArrowButton';
import { GlassRadioGroup } from './GlassRadioGroup';

export interface BatchSchedulesPanelProps {
  scheduleEnabled: boolean;
  scheduleTime: string;
  scheduleIntervalMinutes: number;
  onChangeScheduleEnabled: (enabled: boolean) => void;
  onChangeScheduleTime: (time: string) => void;
  onChangeScheduleIntervalMinutes: (minutes: number) => void;
  onGoToBatchJobs?: () => void;
  onNavigatePath?: (path: string) => void;
}

const SCHEDULE_INTERVAL_PRESETS: Array<{ value: number; label: string }> = [
  { value: 15, label: '每隔 15 分钟' },
  { value: 30, label: '每隔 30 分钟' },
  { value: 60, label: '每隔 1 小时' },
  { value: 120, label: '每隔 2 小时' },
  { value: 180, label: '每隔 3 小时' },
  { value: 240, label: '每隔 4 小时' },
  { value: 360, label: '每隔 6 小时' },
  { value: 720, label: '每隔 12 小时' },
  { value: 1440, label: '每天执行一次（24 小时）' },
];

interface ConnectionCheckResult {
  ok?: boolean;
  message?: string;
  s3?: { ok?: boolean; message?: string };
  oracle?: { ok?: boolean; message?: string };
  local?: { ok?: boolean; message?: string };
}

const DEFAULT_DAILY_SCHEDULE_TIME = '11:30,16:30';

function parseScheduleTimes(timeStr: string): Array<{ hour: number; minute: number; label: string }> {
  const tokens = (timeStr || DEFAULT_DAILY_SCHEDULE_TIME)
    .replace(/，/g, ',')
    .split(',')
    .map((s) => s.trim())
    .filter(Boolean);
  const seen = new Set<string>();
  const parsed: Array<{ hour: number; minute: number; label: string }> = [];
  for (const tok of tokens) {
    const match = /^(\d{1,2}):(\d{2})$/.exec(tok);
    if (!match) continue;
    const hour = Number(match[1]);
    const minute = Number(match[2]);
    if (hour < 0 || hour > 23 || minute < 0 || minute > 59) continue;
    const label = `${String(hour).padStart(2, '0')}:${String(minute).padStart(2, '0')}`;
    if (!seen.has(label)) {
      seen.add(label);
      parsed.push({ hour, minute, label });
    }
  }
  if (parsed.length === 0) {
    return [
      { hour: 11, minute: 30, label: '11:30' },
      { hour: 16, minute: 30, label: '16:30' },
    ];
  }
  return parsed.sort((a, b) => a.hour * 60 + a.minute - (b.hour * 60 + b.minute));
}

function computeUpcomingRuns(timeStr: string, intervalMinutes: number, count = 5): Date[] {
  const times = parseScheduleTimes(timeStr);
  const now = new Date();
  const results: Date[] = [];

  if (times.length > 1) {
    for (let dayOffset = 0; dayOffset < 10 && results.length < count; dayOffset += 1) {
      for (const slot of times) {
        const d = new Date(now);
        d.setDate(d.getDate() + dayOffset);
        d.setHours(slot.hour, slot.minute, 0, 0);
        if (d.getTime() > now.getTime() && results.length < count) {
          results.push(d);
        }
      }
    }
    return results;
  }

  const { hour: hh, minute: mm } = times[0];
  const mins = Math.max(1, Math.min(1440, Math.round(intervalMinutes || 1440)));

  const anchorForDay = (dayOffset: number) => {
    const d = new Date(now);
    d.setDate(d.getDate() + dayOffset);
    d.setHours(hh, mm, 0, 0);
    return d;
  };

  if (mins >= 1440) {
    let dayOffset = anchorForDay(0).getTime() > now.getTime() ? 0 : 1;
    while (results.length < count) {
      results.push(anchorForDay(dayOffset));
      dayOffset += 1;
    }
    return results;
  }

  const stepMs = mins * 60_000;
  for (let dayOffset = 0; dayOffset < 7 && results.length < count; dayOffset += 1) {
    const start = anchorForDay(dayOffset);
    const nextDay = new Date(start);
    nextDay.setDate(nextDay.getDate() + 1);
    nextDay.setHours(0, 0, 0, 0);
    let cursor = start.getTime();
    if (dayOffset === 0 && cursor <= now.getTime()) {
      const steps = Math.floor((now.getTime() - cursor) / stepMs) + 1;
      cursor += steps * stepMs;
    }
    while (cursor < nextDay.getTime() && results.length < count) {
      results.push(new Date(cursor));
      cursor += stepMs;
    }
  }
  return results;
}

function formatRunStamp(d: Date): string {
  const now = new Date();
  const sameDay =
    d.getFullYear() === now.getFullYear() &&
    d.getMonth() === now.getMonth() &&
    d.getDate() === now.getDate();
  const tomorrow = new Date(now);
  tomorrow.setDate(tomorrow.getDate() + 1);
  const isTomorrow =
    d.getFullYear() === tomorrow.getFullYear() &&
    d.getMonth() === tomorrow.getMonth() &&
    d.getDate() === tomorrow.getDate();
  const hhmm = `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
  if (sameDay) return `今日 ${hhmm}`;
  if (isTomorrow) return `明日 ${hhmm}`;
  return `${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')} ${hhmm}`;
}

function formatRelativeCountdown(target: Date | null): string {
  if (!target) return '已暂停';
  const diffMs = target.getTime() - Date.now();
  if (diffMs <= 60_000) return '即将触发';
  const totalMins = Math.round(diffMs / 60_000);
  if (totalMins < 60) return `约 ${totalMins} 分钟后`;
  const hrs = Math.floor(totalMins / 60);
  const rem = totalMins % 60;
  return rem > 0 ? `约 ${hrs} 小时 ${rem} 分钟后` : `约 ${hrs} 小时后`;
}

function formatIsoShort(iso?: string | null): string {
  if (!iso) return '—';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString('zh-CN', {
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  });
}

function statusBadgeClass(status: string): string {
  if (status === 'COMPLETED') return 'wb-badge-success';
  if (status === 'FAILED' || status === 'INTERRUPTED') return 'wb-badge-danger';
  if (status === 'COMPLETED_WITH_ERRORS') return 'wb-badge-warning';
  if (status === 'RUNNING' || status === 'PENDING') return 'wb-badge-brand';
  return '';
}

export function BatchSchedulesPanel({
  scheduleEnabled,
  scheduleTime,
  scheduleIntervalMinutes,
  onChangeScheduleEnabled,
  onChangeScheduleTime,
  onChangeScheduleIntervalMinutes,
  onGoToBatchJobs,
  onNavigatePath,
}: BatchSchedulesPanelProps) {
  const [health, setHealth] = useState<BatchHealth | null>(null);
  const [recentScheduledJobs, setRecentScheduledJobs] = useState<BatchJob[]>([]);
  const [loading, setLoading] = useState(true);
  const [probing, setProbing] = useState(false);
  const [probeMessage, setProbeMessage] = useState<{ ok: boolean; text: string } | null>(null);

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

  const loadScheduleContext = useCallback(async () => {
    setLoading(true);
    try {
      const [healthRes, jobsRes] = await Promise.all([
        apiJson<{ data?: BatchHealth }>('/api/v1/batch/health'),
        apiJson<{ data?: { jobs?: BatchJob[] } }>(
          '/api/v1/batch/jobs?trigger=SCHEDULE&limit=8&sortBy=createdAt&sortOrder=desc'
        ),
      ]);
      if (healthRes.response.ok && healthRes.data?.data) {
        setHealth(healthRes.data.data);
      }
      if (jobsRes.response.ok && Array.isArray(jobsRes.data?.data?.jobs)) {
        setRecentScheduledJobs(jobsRes.data.data.jobs);
      }
    } catch {
      // Non-blocking fallback
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadScheduleContext();
  }, [loadScheduleContext]);

  const runConnectionProbe = async () => {
    if (probing) return;
    setProbing(true);
    setProbeMessage(null);
    try {
      const { response, data } = await apiJson<{
        data?: ConnectionCheckResult;
        error?: { message?: string };
      }>('/api/v1/batch/connections/check', { method: 'POST' });
      if (!response.ok) {
        setProbeMessage({
          ok: false,
          text: data?.error?.message || '连通性探测失败，请检查对象存储或基准源配置',
        });
        return;
      }
      const res = data?.data;
      const parts: string[] = [];
      if (res?.s3) parts.push(`对象存储：${res.s3.ok ? '正常' : res.s3.message || '异常'}`);
      if (res?.oracle) parts.push(`Oracle：${res.oracle.ok ? '正常' : res.oracle.message || '异常'}`);
      if (res?.local) parts.push(`本地目录：${res.local.ok ? '正常' : res.local.message || '异常'}`);
      setProbeMessage({
        ok: res?.ok !== false,
        text: parts.length > 0 ? `探测完成：${parts.join(' · ')}` : res?.message || '所有已配置数据源连通正常。',
      });
      void loadScheduleContext();
    } catch (err) {
      setProbeMessage({
        ok: false,
        text: err instanceof Error ? err.message : '探测请求失败',
      });
    } finally {
      setProbing(false);
    }
  };

  const parsedTimes = useMemo(() => parseScheduleTimes(scheduleTime), [scheduleTime]);
  const isMultiSlotDaily = parsedTimes.length > 1;

  const updateSlotTime = (index: number, nextValue: string) => {
    if (!nextValue) return;
    const labels = parsedTimes.map((item) => item.label);
    labels[index] = nextValue;
    onChangeScheduleTime(labels.join(','));
  };

  const addSlotTime = () => {
    const labels = parsedTimes.map((item) => item.label);
    const candidates = ['11:30', '16:30', '09:00', '14:00', '18:00', '20:00'];
    const nextSlot = candidates.find((c) => !labels.includes(c)) || '18:00';
    onChangeScheduleTime([...labels, nextSlot].join(','));
    if (scheduleIntervalMinutes < 1440) {
      onChangeScheduleIntervalMinutes(1440);
    }
  };

  const removeSlotTime = (index: number) => {
    if (parsedTimes.length <= 1) return;
    const labels = parsedTimes.filter((_, i) => i !== index).map((item) => item.label);
    onChangeScheduleTime(labels.join(','));
  };

  const upcomingRuns = useMemo(
    () => computeUpcomingRuns(scheduleTime, scheduleIntervalMinutes, 5),
    [scheduleTime, scheduleIntervalMinutes]
  );

  const nextRunDate = useMemo(() => {
    if (!scheduleEnabled) return null;
    if (health?.nextScheduledAt) {
      const parsed = new Date(health.nextScheduledAt);
      if (!Number.isNaN(parsed.getTime()) && parsed.getTime() > Date.now()) {
        return parsed;
      }
    }
    return upcomingRuns[0] ?? null;
  }, [scheduleEnabled, health?.nextScheduledAt, upcomingRuns]);

  const recentSuccessCount = recentScheduledJobs.filter((j) => j.status === 'COMPLETED').length;
  const batchReady = health ? (health.batchReady ?? health.s3Configured) : true;

  return (
    <div className="space-y-6">
      {/* Module 1: 4-Cell Schedule Telemetry Strip */}
      <section className="glass-panel rounded-none" aria-label="调度运行概览">
        <div className="wb-hairline-grid grid-cols-2 lg:grid-cols-4">
          <div className="wb-hairline-cell px-5 py-4 space-y-1">
            <div className="wb-meta">调度器状态</div>
            <div className="wb-kpi-value text-[18px] text-ink-900 flex items-center gap-1.5">
              <Activity className={`w-4 h-4 shrink-0 ${scheduleEnabled ? 'text-success' : 'text-ink-400'}`} />
              <span>{scheduleEnabled ? '自动调度运行中' : '已暂停自动触发'}</span>
            </div>
            <div className="wb-meta text-[12px]">
              {health?.workerMode === 'process_pool'
                ? `进程池 · ${health.concurrency ?? 2} 并发`
                : `并发 ${health?.concurrency ?? 2} · 超时 ${health?.itemTimeoutSeconds ?? 300}s`}
            </div>
          </div>

          <div className="wb-hairline-cell px-5 py-4 space-y-1">
            <div className="wb-meta">下次自动触发</div>
            <div className="wb-kpi-value wb-num text-[18px] text-ink-900">
              {nextRunDate ? formatRunStamp(nextRunDate) : '—'}
            </div>
            <div className="wb-meta text-[12px]">
              {scheduleEnabled ? formatRelativeCountdown(nextRunDate) : '开启定时后自动排程'}
            </div>
          </div>

          <div className="wb-hairline-cell px-5 py-4 space-y-1">
            <div className="wb-meta">扫描窗口与周期</div>
            <div className="wb-kpi-value wb-num text-[18px] text-ink-900">
              {isMultiSlotDaily
                ? `每日 ${parsedTimes.length} 次`
                : scheduleIntervalMinutes >= 1440
                  ? '每日 1 次'
                  : `每 ${scheduleIntervalMinutes} 分钟`}
            </div>
            <div className="wb-meta wb-num text-[12px]">
              {isMultiSlotDaily
                ? `固定时刻 ${parsedTimes.map((t) => t.label).join('、')}`
                : `首班 ${parsedTimes[0]?.label || '11:30'}`}{' '}
              · {health?.batchTimezone || 'Asia/Shanghai'}
            </div>
          </div>

          <div className="wb-hairline-cell px-5 py-4 space-y-1">
            <div className="wb-meta">最近定时批次</div>
            <div className="wb-kpi-value wb-num text-[18px] text-ink-900">
              {recentScheduledJobs.length > 0
                ? `${recentSuccessCount} / ${recentScheduledJobs.length} 成功`
                : '暂无记录'}
            </div>
            <div className="wb-meta wb-num text-[12px]">
              最近触发：{formatIsoShort(health?.lastScheduledAt || recentScheduledJobs[0]?.createdAt)}
            </div>
          </div>
        </div>
      </section>

      {/* Module 2: Schedule Strategy & Live Upcoming Preview */}
      <section id="settings-batch" className="glass-panel rounded-none scroll-mt-32" aria-label="定时调度策略配置">
        <div className="px-6 sm:px-7 py-5 flex flex-wrap items-start justify-between gap-4 border-b border-border-subtle">
          <div className="space-y-1">
            <div className="flex flex-wrap items-center gap-2.5">
              <h3 className="wb-subtitle">定时扫描策略</h3>
              <span className={`wb-badge ${scheduleEnabled ? 'wb-badge-brand' : ''}`}>
                {scheduleEnabled ? '已开启' : '已暂停'}
              </span>
              <span className="wb-badge">增量去重 · 跨批补齐</span>
            </div>
            <p className="wb-meta">
              按锚点时刻与滚动间隔自动扫描增量保单，修改后点击页面底部保存立即生效。
            </p>
          </div>
          <GlassRadioGroup
            ariaLabel="定时调度开关"
            value={scheduleEnabled ? 'ON' : 'OFF'}
            onChange={(val) => onChangeScheduleEnabled(val === 'ON')}
            options={[
              { value: 'ON', label: '开启自动调度' },
              { value: 'OFF', label: '暂停调度' },
            ]}
          />
        </div>

        <div className={`divide-y divide-border-subtle transition-opacity ${scheduleEnabled ? 'opacity-100' : 'opacity-65'}`}>
          <div className="px-6 sm:px-7 py-4 flex flex-wrap items-center justify-between gap-4">
            <div className="space-y-0.5 max-w-xl">
              <div className="text-[14px] font-medium text-ink-900">每日自动执行时刻</div>
              <p className="wb-meta text-[12.5px]">
                默认每天中午 11:30 与下午 16:30 自动执行两次；支持增减固定执行时刻。
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-2 shrink-0">
              {parsedTimes.map((slot, idx) => (
                <div key={`${slot.label}-${idx}`} className="flex items-center gap-1">
                  <Clock className="w-3.5 h-3.5 text-ink-500" />
                  <input
                    type="time"
                    aria-label={`每日执行时刻 ${idx + 1}`}
                    disabled={!scheduleEnabled}
                    value={slot.label}
                    onChange={(e) => updateSlotTime(idx, e.target.value)}
                    className="wb-input wb-num h-9 px-2.5 text-[13.5px]"
                  />
                  {parsedTimes.length > 1 && (
                    <button
                      type="button"
                      disabled={!scheduleEnabled}
                      onClick={() => removeSlotTime(idx)}
                      aria-label={`移除时刻 ${slot.label}`}
                      className="wb-btn-secondary h-9 w-8 px-0 inline-flex items-center justify-center text-ink-500 hover:text-danger"
                    >
                      <X className="w-3.5 h-3.5" />
                    </button>
                  )}
                </div>
              ))}
              {parsedTimes.length < 6 && (
                <button
                  type="button"
                  disabled={!scheduleEnabled}
                  onClick={addSlotTime}
                  className="wb-btn-secondary h-9 px-2.5 text-[12.5px] inline-flex items-center gap-1"
                >
                  <Plus className="w-3.5 h-3.5" />
                  <span>添加时刻</span>
                </button>
              )}
              {scheduleTime !== DEFAULT_DAILY_SCHEDULE_TIME && (
                <button
                  type="button"
                  disabled={!scheduleEnabled}
                  onClick={() => {
                    onChangeScheduleTime(DEFAULT_DAILY_SCHEDULE_TIME);
                    onChangeScheduleIntervalMinutes(1440);
                  }}
                  className="wb-btn-secondary h-9 px-2.5 text-[12.5px]"
                >
                  恢复默认 (11:30 / 16:30)
                </button>
              )}
            </div>
          </div>

          {!isMultiSlotDaily && (
            <div className="px-6 sm:px-7 py-4 flex flex-wrap items-center justify-between gap-4">
              <div className="space-y-0.5 max-w-xl">
                <div className="text-[14px] font-medium text-ink-900">滚动执行间隔</div>
                <p className="wb-meta text-[12.5px]">
                  仅配置单个时刻时生效；支持快捷预设或 1–1440 分钟自定义（1440 分钟即每天仅执行 1 次）。
                </p>
              </div>
              <div className="flex flex-wrap items-center gap-2 shrink-0">
                <select
                  aria-label="批量任务执行间隔"
                  disabled={!scheduleEnabled}
                  value={
                    SCHEDULE_INTERVAL_PRESETS.some((p) => p.value === scheduleIntervalMinutes)
                      ? String(scheduleIntervalMinutes)
                      : 'custom'
                  }
                  onChange={(e) => {
                    if (e.target.value !== 'custom') {
                      onChangeScheduleIntervalMinutes(Number(e.target.value));
                    }
                  }}
                  className="wb-input h-9 px-3 pr-8 text-[13.5px]"
                >
                  {SCHEDULE_INTERVAL_PRESETS.map((preset) => (
                    <option key={preset.value} value={String(preset.value)}>
                      {preset.label}
                    </option>
                  ))}
                  {!SCHEDULE_INTERVAL_PRESETS.some((p) => p.value === scheduleIntervalMinutes) && (
                    <option value="custom">自定义 ({scheduleIntervalMinutes} 分钟)</option>
                  )}
                </select>
                <input
                  type="number"
                  aria-label="自定义执行间隔分钟"
                  min={1}
                  max={1440}
                  disabled={!scheduleEnabled}
                  value={scheduleIntervalMinutes}
                  onChange={(e) => {
                    const val = Number(e.target.value);
                    if (!Number.isNaN(val)) {
                      onChangeScheduleIntervalMinutes(Math.max(1, Math.min(1440, Math.round(val))));
                    }
                  }}
                  className="wb-input wb-num h-9 w-[84px] px-2.5 text-[13.5px]"
                />
                <span className="wb-meta text-[12.5px]">分钟</span>
              </div>
            </div>
          )}

          <div className="px-6 sm:px-7 py-4 space-y-2 bg-surface-1/35">
            <div className="flex items-center justify-between gap-2">
              <span className="text-[13px] font-medium text-ink-800">未来 5 次预计触发预览</span>
              <span className="wb-meta text-[12px]">
                {scheduleEnabled ? '按当前参数实时推演' : '定时调度已暂停'}
              </span>
            </div>
            <div className="flex flex-wrap gap-2">
              {scheduleEnabled ? (
                upcomingRuns.map((dt, idx) => (
                  <span
                    key={dt.toISOString()}
                    className={`wb-badge wb-num ${idx === 0 ? 'wb-badge-brand' : ''}`}
                  >
                    #{idx + 1} · {formatRunStamp(dt)}
                  </span>
                ))
              ) : (
                <span className="wb-meta text-[12.5px]">开启自动调度后自动推演未来触发窗口。</span>
              )}
            </div>
          </div>
        </div>
      </section>

      {/* Module 3: Compact Pipeline Readiness Strip (Zero duplication of Datasources page) */}
      <section className="glass-panel rounded-none px-6 sm:px-7 py-4 space-y-3" aria-label="调度底座连通性预检">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-3 text-[13px]">
            <span className="font-medium text-ink-900">执行底座</span>
            <span className={`wb-badge ${batchReady ? 'wb-badge-success' : 'wb-badge-warning'}`}>
              {batchReady ? '就绪' : '存在未就绪项'}
            </span>
            <span className="inline-flex items-center gap-1.5 text-ink-700">
              <span>青云存储：</span>
              <span className={`wb-badge ${health?.s3Configured ? 'wb-badge-success' : 'wb-badge-warning'}`}>
                {health?.s3Configured ? '正常' : '未配置'}
              </span>
            </span>
            {health?.pipelineMode === 'QINGCLOUD_ORACLE' ? (
              <span className="inline-flex items-center gap-1.5 text-ink-700">
                <span>Oracle：</span>
                <span
                  className={`wb-badge ${
                    health.oracleConfigured && health.oracleDriverAvailable
                      ? 'wb-badge-success'
                      : 'wb-badge-warning'
                  }`}
                >
                  {health.oracleConfigured && health.oracleDriverAvailable ? '就绪' : '待配置'}
                </span>
              </span>
            ) : (
              <span className="inline-flex items-center gap-1.5 text-ink-700">
                <span>本地基准目录：</span>
                <span
                  className={`wb-badge ${
                    health?.vendorPdfDirReady !== false && health?.oldContractDirReady !== false
                      ? 'wb-badge-success'
                      : 'wb-badge-warning'
                  }`}
                >
                  {health?.vendorPdfDirReady !== false && health?.oldContractDirReady !== false
                    ? '可用'
                    : '不可用'}
                </span>
              </span>
            )}
            <span className="inline-flex items-center gap-1 text-ink-600 text-[12px]">
              <ShieldCheck className="w-3.5 h-3.5 text-success" />
              <span>源 PDF 原位只读</span>
            </span>
          </div>

          <div className="flex flex-wrap items-center gap-2 shrink-0">
            <button
              type="button"
              onClick={() => void runConnectionProbe()}
              disabled={probing}
              className="wb-btn-secondary h-8 px-3 text-[12.5px]"
            >
              {probing ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Server className="w-3.5 h-3.5" />}
              <span>{probing ? '探测中…' : '探测连通性'}</span>
            </button>
            <CtaArrowButton
              label="数据源管理"
              onClick={() => navigateTo(SETTINGS_DATASOURCES_PATH)}
            />
          </div>
        </div>

        {probeMessage && (
          <div
            role="status"
            className={`px-3.5 py-2 border text-[13px] flex items-center gap-2 ${
              probeMessage.ok
                ? 'border-success-line bg-success-soft/80 text-success'
                : 'border-danger-line bg-danger-soft/80 text-danger'
            }`}
          >
            {probeMessage.ok ? (
              <CheckCircle2 className="w-4 h-4 shrink-0" />
            ) : (
              <AlertCircle className="w-4 h-4 shrink-0" />
            )}
            <span>{probeMessage.text}</span>
          </div>
        )}
      </section>

      {/* Module 4: Recent Scheduled Executions History */}
      <section className="glass-panel rounded-none" aria-label="最近定时触发记录">
        <div className="px-6 sm:px-7 py-4 flex flex-wrap items-center justify-between gap-3 border-b border-border-subtle">
          <div className="space-y-0.5">
            <h3 className="wb-subtitle">最近定时触发记录</h3>
            <p className="wb-meta">最近 8 次定时自动触发的批次状态；完整明细与报告导出请前往「批量任务」。</p>
          </div>
          <div className="flex items-center gap-2 shrink-0">
            <button
              type="button"
              onClick={() => void loadScheduleContext()}
              disabled={loading}
              className="wb-btn-secondary h-8 px-3 text-[12.5px]"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
              <span>刷新</span>
            </button>
            {onGoToBatchJobs && (
              <CtaArrowButton label="前往批量任务" onClick={onGoToBatchJobs} />
            )}
          </div>
        </div>

        {loading && recentScheduledJobs.length === 0 ? (
          <div className="py-10 flex items-center justify-center gap-2 wb-meta">
            <Loader2 className="w-4 h-4 animate-spin text-brand-600" />
            <span>正在加载定时执行历史…</span>
          </div>
        ) : recentScheduledJobs.length === 0 ? (
          <div className="px-6 sm:px-7 py-10 text-center space-y-1">
            <p className="wb-card-title text-ink-800 text-[14px]">暂无定时触发记录</p>
            <p className="wb-meta text-[12.5px]">开启自动调度并保存后，系统到点自动扫描并在此记录状态。</p>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="wb-table w-full text-left border-collapse">
              <thead>
                <tr className="border-b border-border-strong bg-surface-2/60 text-[12.5px] text-ink-600">
                  <th className="py-2.5 px-5 font-semibold">触发时间</th>
                  <th className="py-2.5 px-4 font-semibold">批次名称</th>
                  <th className="py-2.5 px-4 font-semibold">执行状态</th>
                  <th className="py-2.5 px-4 font-semibold text-right">处理份数</th>
                  <th className="py-2.5 px-5 font-semibold text-right">检出差异 / 失败</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border-subtle text-[13px]">
                {recentScheduledJobs.map((job) => (
                  <tr
                    key={job.id}
                    className={`hover:bg-brand-50/30 transition-colors ${onGoToBatchJobs ? 'cursor-pointer' : ''}`}
                    onClick={onGoToBatchJobs}
                  >
                    <td className="py-3 px-5 wb-mono text-[12.5px] text-ink-700 whitespace-nowrap">
                      {formatIsoShort(job.createdAt)}
                    </td>
                    <td className="py-3 px-4 text-ink-900 font-medium max-w-[280px] truncate">
                      {formatBatchJobDisplayName(job.name, {
                        trigger: job.trigger,
                        jobType: job.jobType,
                        fallbackId: job.id.slice(0, 8),
                      })}
                    </td>
                    <td className="py-3 px-4 whitespace-nowrap">
                      <span className={`wb-badge ${statusBadgeClass(job.status)}`}>
                        {BATCH_STATUS_LABELS[job.status] || job.status}
                      </span>
                    </td>
                    <td className="py-3 px-4 wb-num text-right text-ink-800 whitespace-nowrap">
                      {job.successItems ?? 0} / {job.totalItems ?? 0}
                    </td>
                    <td className="py-3 px-5 wb-num text-right whitespace-nowrap">
                      <span className={(job.diffCount ?? 0) > 0 ? 'text-danger font-medium' : 'text-ink-600'}>
                        {job.diffCount ?? 0} 差异
                      </span>
                      <span className="text-ink-400 mx-1.5">·</span>
                      <span className={(job.failedItems ?? 0) > 0 ? 'text-danger font-medium' : 'text-ink-500'}>
                        {job.failedItems ?? 0} 失败
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}

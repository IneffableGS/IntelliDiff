import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertCircle,
  ChevronDown,
  Clock,
  Eye,
  EyeOff,
  Loader2,
  Plus,
  RotateCcw,
  X,
} from 'lucide-react';
import { IgnoreRule, IgnoreRuleType } from '../types/contract';
import { BatchEmailAttachmentSummary, BatchJob } from '../types/batch';
import { apiJson } from '../utils/api';
import { CORE_FIELD_OPTIONS, defaultCoreFieldKeys } from '../utils/coreFields';
import { AuditLogsModal } from './AuditLogsModal';
import { BatchEmailAttachmentSummaryCard } from './BatchEmailAttachmentSummaryCard';
import { GlassRadioGroup } from './GlassRadioGroup';
import { CtaArrowButton } from './CtaArrowButton';
import { SystemDiagnosticsSection } from './SystemDiagnosticsSection';
import type { PlatformCapabilitiesResponse } from '../types/unifiedCompare';
import type { SettingsRouteSection } from '../workbenchRoutes';

type SettingsTabId = 'all' | 'fields' | 'batch' | 'whitelist' | 'alerts' | 'llm' | 'diagnostics';

export interface AlertEvents {
  batchJobErrors: boolean;
  batchBlocker: boolean;
  scheduleTriggerFailed: boolean;
}

export interface AlertLastResult {
  ok: boolean;
  message: string;
  event: string;
  at: string;
  level?: string;
  category?: string;
  jobId?: string;
  subject?: string;
  attachment?: {
    filename?: string;
    sizeBytes?: number;
    jobId?: string;
    status?: string;
    errorMessage?: string;
  } | null;
}

export interface AlertSettings {
  enabled: boolean;
  smtpHost: string;
  smtpPort: number;
  smtpUseTls: boolean;
  smtpUsername: string;
  smtpPasswordSet: boolean;
  recipients: string[];
  pairingWaitingThreshold: number;
  attachSourceJson: boolean;
  events: AlertEvents;
  lastResult: AlertLastResult | null;
}

export interface LlmAssistSettings {
  enabled: boolean;
  maxBatchSize: number;
  maxConcurrency: number;
  timeoutSeconds: number;
  maxRetries: number;
  tokenBudget: number;
  allowFallbackExtract: boolean;
  allowExternalModel: boolean;
}

export interface WorkbenchSettings {
  focusFields: string[];
  scheduleEnabled: boolean;
  scheduleTime: string;
  scheduleIntervalMinutes?: number;
  scheduleSummary?: string;
  scheduleCron: string;
  scanPrefix: string;
  oldSourceMode?: 'LOCAL_DIR' | 'S3_PREFIX';
  oldScanPrefix?: string;
  alerts: AlertSettings;
  llmAssist?: LlmAssistSettings;
  updatedAt: string;
}

interface WorkbenchSettingsPanelProps {
  onSaved?: (settings: WorkbenchSettings) => void;
  onAdminTokenStatus?: (required: boolean) => void;
  onOpenAuditLogs?: () => void;
  onGoToBatchJobs?: () => void;
  onIgnoreRulesChanged?: () => void;
  capabilities?: PlatformCapabilitiesResponse;
  capabilitiesStatus?: 'loading' | 'live' | 'fallback_offline' | 'denied';
  routeSection?: SettingsRouteSection | null;
}

interface SettingsSnapshot {
  focusFields: string[];
  scheduleEnabled: boolean;
  scheduleTime: string;
  scheduleIntervalMinutes: number;
  scanPrefix: string;
  oldSourceMode: 'LOCAL_DIR' | 'S3_PREFIX';
  oldScanPrefix: string;
  alertsEnabled: boolean;
  smtpHost: string;
  smtpPort: number;
  smtpUseTls: boolean;
  smtpUsername: string;
  recipients: string[];
  pairingWaitingThreshold: number;
  attachSourceJson: boolean;
  llmEnabled: boolean;
  llmTimeoutSeconds: number;
  llmMaxBatchSize: number;
  llmAllowFallbackExtract: boolean;
}

const DEFAULT_LLM_ASSIST: LlmAssistSettings = {
  enabled: true,
  maxBatchSize: 20,
  maxConcurrency: 2,
  timeoutSeconds: 30,
  maxRetries: 1,
  tokenBudget: 6000,
  allowFallbackExtract: false,
  allowExternalModel: false,
};

const DEFAULT_ALERTS: AlertSettings = {
  enabled: false,
  smtpHost: '',
  smtpPort: 465,
  smtpUseTls: true,
  smtpUsername: '',
  smtpPasswordSet: false,
  recipients: [],
  pairingWaitingThreshold: 10,
  attachSourceJson: false,
  events: {
    batchJobErrors: true,
    batchBlocker: true,
    scheduleTriggerFailed: true,
  },
  lastResult: null,
};

const AUTO_ALERT_HINTS = [
  'P1：批量失败/中断、扫描失败、服务重启中断、严重不一致文档、定时未能启动',
  'P2：待配对文档积压达到阈值（可配置，默认 10）',
  'P3：上述风险解除后发送恢复通知（含定时恢复、任务恢复、积压缓解）',
];

const CORE_SIX_FIELD_KEYS = [
  'ContNo',
  'AppntName',
  'InsuredName',
  'RiskName',
  'Amnt',
  'ShiftPremAndPrem',
];

const FIELD_GROUPS: Array<{ id: string; title: string; keys: string[] }> = [
  {
    id: 'basic',
    title: '基础单证',
    keys: ['ContNo', 'PrtNo', 'CValiDate'],
  },
  {
    id: 'identity',
    title: '人名与证件',
    keys: [
      'AppntName',
      'AppntIDNo',
      'InsuredName',
      'InsuredIDNo',
      'InsuredIdTypeValidDate',
    ],
  },
  {
    id: 'coverage',
    title: '险种与保费',
    keys: ['RiskName', 'Amnt', 'PayIntv', 'PayYears', 'Years', 'ShiftPremAndPrem'],
  },
  {
    id: 'bank',
    title: '银行与受益人',
    keys: ['AppntBankAccNo', 'BnfNames'],
  },
];

const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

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

function computeNextScheduleBadge(timeStr: string, intervalMinutes = 60): string {
  const match = /^(\d{1,2}):(\d{2})$/.exec((timeStr || '').trim());
  if (!match) return `今日 ${timeStr || '08:00'}`;
  const hh = Number(match[1]);
  const mm = Number(match[2]);
  const mins = Math.max(1, Math.min(1440, Math.round(intervalMinutes || 60)));
  const now = new Date();
  const dayStart = new Date(now);
  dayStart.setHours(hh, mm, 0, 0);

  let target: Date;
  if (mins >= 1440) {
    target = dayStart.getTime() > now.getTime() ? dayStart : new Date(dayStart.getTime() + 86400_000);
  } else if (now.getTime() < dayStart.getTime()) {
    target = dayStart;
  } else {
    const stepMs = mins * 60_000;
    const steps = Math.floor((now.getTime() - dayStart.getTime()) / stepMs) + 1;
    const candidate = new Date(dayStart.getTime() + steps * stepMs);
    if (
      candidate.getFullYear() === now.getFullYear() &&
      candidate.getMonth() === now.getMonth() &&
      candidate.getDate() === now.getDate()
    ) {
      target = candidate;
    } else {
      target = new Date(dayStart);
      target.setDate(target.getDate() + 1);
    }
  }
  const sameDay =
    target.getFullYear() === now.getFullYear() &&
    target.getMonth() === now.getMonth() &&
    target.getDate() === now.getDate();
  const dayLabel = sameDay ? '今日' : '明日';
  return `${dayLabel} ${String(target.getHours()).padStart(2, '0')}:${String(target.getMinutes()).padStart(2, '0')}`;
}

function sameSortedStrings(a: string[], b: string[]): boolean {
  if (a.length !== b.length) return false;
  const sa = [...a].sort();
  const sb = [...b].sort();
  return sa.every((v, i) => v === sb[i]);
}

function makeDefaultSnapshot(): SettingsSnapshot {
  return {
    focusFields: defaultCoreFieldKeys(),
    scheduleEnabled: false,
    scheduleTime: '08:00',
    scheduleIntervalMinutes: 60,
    scanPrefix: '',
    oldSourceMode: 'LOCAL_DIR',
    oldScanPrefix: '',
    alertsEnabled: false,
    smtpHost: '',
    smtpPort: 465,
    smtpUseTls: true,
    smtpUsername: '',
    recipients: [],
    pairingWaitingThreshold: 10,
    attachSourceJson: false,
    llmEnabled: DEFAULT_LLM_ASSIST.enabled,
    llmTimeoutSeconds: DEFAULT_LLM_ASSIST.timeoutSeconds,
    llmMaxBatchSize: DEFAULT_LLM_ASSIST.maxBatchSize,
    llmAllowFallbackExtract: DEFAULT_LLM_ASSIST.allowFallbackExtract,
  };
}

export function WorkbenchSettingsPanel({
  onSaved,
  onAdminTokenStatus,
  onOpenAuditLogs,
  onGoToBatchJobs,
  onIgnoreRulesChanged,
  capabilities,
  capabilitiesStatus,
  routeSection = null,
}: WorkbenchSettingsPanelProps) {
  const [settingsTab, setSettingsTab] = useState<SettingsTabId>('all');
  const [focusFields, setFocusFields] = useState<string[]>(() => defaultCoreFieldKeys());
  const [fieldQuery, setFieldQuery] = useState('');
  const [fieldGuardNotice, setFieldGuardNotice] = useState<string | null>(null);

  const [scheduleEnabled, setScheduleEnabled] = useState(false);
  const [scheduleTime, setScheduleTime] = useState('08:00');
  const [scheduleIntervalMinutes, setScheduleIntervalMinutes] = useState(60);
  const [scanPrefix, setScanPrefix] = useState('');
  const [oldSourceMode, setOldSourceMode] = useState<'LOCAL_DIR' | 'S3_PREFIX'>('LOCAL_DIR');
  const [oldScanPrefix, setOldScanPrefix] = useState('');

  const [alerts, setAlerts] = useState<AlertSettings>(DEFAULT_ALERTS);
  const [llmAssist, setLlmAssist] = useState<LlmAssistSettings>(DEFAULT_LLM_ASSIST);
  const [smtpPassword, setSmtpPassword] = useState('');
  const [showSmtpPassword, setShowSmtpPassword] = useState(false);
  const [recipientDraft, setRecipientDraft] = useState('');
  const [recipientError, setRecipientError] = useState<string | null>(null);

  const [ignoreRules, setIgnoreRules] = useState<IgnoreRule[]>([]);
  const [addRuleOpen, setAddRuleOpen] = useState(false);
  const [confirmDeleteRuleId, setConfirmDeleteRuleId] = useState<string | null>(null);
  const [ruleType, setRuleType] = useState<IgnoreRuleType>('field');
  const [ruleName, setRuleName] = useState('');
  const [rulePrefix, setRulePrefix] = useState('');
  const [ruleFieldKey, setRuleFieldKey] = useState('');
  const [rulePage, setRulePage] = useState('1');
  const [ruleX1, setRuleX1] = useState('0.05');
  const [ruleY1, setRuleY1] = useState('0.05');
  const [ruleX2, setRuleX2] = useState('0.95');
  const [ruleY2, setRuleY2] = useState('0.18');
  const [ruleTol, setRuleTol] = useState('1.0');
  const [ruleReason, setRuleReason] = useState('');
  const [ruleSaving, setRuleSaving] = useState(false);

  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [testing, setTesting] = useState(false);
  const [localAuditOpen, setLocalAuditOpen] = useState(false);
  const [alertsExpanded, setAlertsExpanded] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [savedNote, setSavedNote] = useState('');
  const [savedSnapshot, setSavedSnapshot] = useState<SettingsSnapshot>(() => makeDefaultSnapshot());

  // Pre-send batch JSON attachment preview state (active only when alerts.attachSourceJson is ON)
  const [recentBatchJobs, setRecentBatchJobs] = useState<BatchJob[]>([]);
  const [previewJobId, setPreviewJobId] = useState<string | null>(null);
  const [attachmentSummary, setAttachmentSummary] = useState<BatchEmailAttachmentSummary | null>(null);
  const [attachmentLoading, setAttachmentLoading] = useState(false);
  const [attachmentError, setAttachmentError] = useState<string | null>(null);
  const [batchMailSending, setBatchMailSending] = useState(false);
  const [batchMailNote, setBatchMailNote] = useState<string | null>(null);
  const [batchMailError, setBatchMailError] = useState<string | null>(null);
  const attachmentReqSeqRef = useRef(0);

  const fieldOptionMap = useMemo(() => {
    const map = new Map(CORE_FIELD_OPTIONS.map((opt) => [opt.fieldKey, opt]));
    return map;
  }, []);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const { response, data } = await apiJson<{
          data?: { settings?: WorkbenchSettings; adminTokenRequired?: boolean };
          error?: { message?: string };
        }>('/api/v1/workbench-settings');
        if (cancelled) return;
        if (typeof data?.data?.adminTokenRequired === 'boolean') {
          onAdminTokenStatus?.(data.data.adminTokenRequired);
        }
        if (!response.ok || !data?.data?.settings) {
          setError(data?.error?.message || '读取设置失败，已展示默认表单');
          return;
        }
        const settings = data.data.settings;
        const resolvedMode: 'LOCAL_DIR' | 'S3_PREFIX' =
          settings.oldSourceMode === 'S3_PREFIX' ? 'S3_PREFIX' : 'LOCAL_DIR';
        const mergedAlerts: AlertSettings = {
          ...DEFAULT_ALERTS,
          ...settings.alerts,
          events: { ...DEFAULT_ALERTS.events, ...settings.alerts?.events },
        };
        const mergedLlm: LlmAssistSettings = {
          ...DEFAULT_LLM_ASSIST,
          ...settings.llmAssist,
        };
        const resolvedInterval = Math.max(
          1,
          Math.min(1440, Number(settings.scheduleIntervalMinutes ?? 60) || 60)
        );
        setFocusFields(settings.focusFields);
        setScheduleEnabled(settings.scheduleEnabled);
        setScheduleTime(settings.scheduleTime || '08:00');
        setScheduleIntervalMinutes(resolvedInterval);
        setScanPrefix(settings.scanPrefix || '');
        setOldSourceMode(resolvedMode);
        setOldScanPrefix(settings.oldScanPrefix || '');
        setAlerts(mergedAlerts);
        setLlmAssist(mergedLlm);
        setSavedSnapshot({
          focusFields: [...settings.focusFields],
          scheduleEnabled: settings.scheduleEnabled,
          scheduleTime: settings.scheduleTime || '08:00',
          scheduleIntervalMinutes: resolvedInterval,
          scanPrefix: settings.scanPrefix || '',
          oldSourceMode: resolvedMode,
          oldScanPrefix: settings.oldScanPrefix || '',
          alertsEnabled: mergedAlerts.enabled,
          smtpHost: mergedAlerts.smtpHost,
          smtpPort: mergedAlerts.smtpPort,
          smtpUseTls: mergedAlerts.smtpUseTls,
          smtpUsername: mergedAlerts.smtpUsername,
          recipients: [...mergedAlerts.recipients],
          pairingWaitingThreshold: mergedAlerts.pairingWaitingThreshold,
          attachSourceJson: Boolean(mergedAlerts.attachSourceJson),
          llmEnabled: mergedLlm.enabled,
          llmTimeoutSeconds: mergedLlm.timeoutSeconds,
          llmMaxBatchSize: mergedLlm.maxBatchSize,
          llmAllowFallbackExtract: mergedLlm.allowFallbackExtract,
        });
        const rulesRes = await apiJson<{ data?: { items?: IgnoreRule[] } }>('/api/v1/ignore-rules');
        if (!cancelled && rulesRes.response.ok && rulesRes.data?.data?.items) {
          setIgnoreRules(rulesRes.data.data.items);
        }
      } catch (err) {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : '读取设置失败，请确认后端服务已启动');
        }
      } finally {
        if (!cancelled) {
          setLoading(false);
        }
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [onAdminTokenStatus]);

  const loadAttachmentSummary = useCallback(async (jobId: string) => {
    const seq = ++attachmentReqSeqRef.current;
    setAttachmentLoading(true);
    setAttachmentError(null);
    setBatchMailNote(null);
    setBatchMailError(null);
    try {
      const { response, data } = await apiJson<{
        data?: { summary?: BatchEmailAttachmentSummary };
        error?: { message?: string };
      }>(`/api/v1/batch/jobs/${encodeURIComponent(jobId)}/email-attachment-summary`);
      if (seq !== attachmentReqSeqRef.current) return;
      if (!response.ok || !data?.data?.summary) {
        setAttachmentSummary(null);
        setAttachmentError(data?.error?.message || '读取源 JSON 附件摘要失败');
        return;
      }
      setAttachmentSummary(data.data.summary);
    } catch (err) {
      if (seq !== attachmentReqSeqRef.current) return;
      setAttachmentSummary(null);
      setAttachmentError(err instanceof Error ? err.message : '读取源 JSON 附件摘要失败');
    } finally {
      if (seq === attachmentReqSeqRef.current) {
        setAttachmentLoading(false);
      }
    }
  }, []);

  useEffect(() => {
    if (!alerts.attachSourceJson) {
      setAttachmentSummary(null);
      setAttachmentError(null);
      setBatchMailNote(null);
      setBatchMailError(null);
      return;
    }
    let cancelled = false;
    (async () => {
      try {
        const { response, data } = await apiJson<{
          data?: { jobs?: BatchJob[] };
        }>('/api/v1/batch/jobs?limit=10&sortBy=createdAt&sortOrder=desc');
        if (cancelled) return;
        const list = response.ok && Array.isArray(data?.data?.jobs) ? data.data.jobs : [];
        setRecentBatchJobs(list);
        if (list.length > 0) {
          const targetId =
            previewJobId && list.some((item) => item.id === previewJobId)
              ? previewJobId
              : list[0].id;
          setPreviewJobId(targetId);
          void loadAttachmentSummary(targetId);
        } else {
          setPreviewJobId(null);
          setAttachmentSummary(null);
        }
      } catch {
        if (!cancelled) {
          setRecentBatchJobs([]);
          setPreviewJobId(null);
        }
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [alerts.attachSourceJson, loadAttachmentSummary, previewJobId]);

  const sendBatchEmailWithAttachment = async () => {
    if (!previewJobId || batchMailSending) return;
    setBatchMailSending(true);
    setBatchMailNote(null);
    setBatchMailError(null);
    try {
      const { response, data } = await apiJson<{
        data?: {
          ok?: boolean;
          attachedSourceJson?: boolean;
          attachment?: { filename?: string };
          alerts?: AlertSettings;
        };
        error?: { message?: string };
      }>(`/api/v1/batch/jobs/${encodeURIComponent(previewJobId)}/email-notifications`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ attachSourceJson: alerts.attachSourceJson }),
      });
      if (data?.data?.alerts) {
        setAlerts((prev) => ({
          ...DEFAULT_ALERTS,
          ...data.data!.alerts,
          attachSourceJson: prev.attachSourceJson,
          events: { ...DEFAULT_ALERTS.events, ...data.data!.alerts!.events },
        }));
      }
      if (!response.ok || !data?.data?.ok) {
        setBatchMailError(data?.error?.message || '批量任务邮件推送失败');
        return;
      }
      setBatchMailNote(
        data.data.attachedSourceJson && data.data.attachment?.filename
          ? `已成功发送批量任务 ${previewJobId} 邮件并附带完整源 JSON（${data.data.attachment.filename}）。`
          : `已成功发送批量任务 ${previewJobId} 邮件。`
      );
    } catch (err) {
      setBatchMailError(err instanceof Error ? err.message : '批量任务邮件推送失败');
    } finally {
      setBatchMailSending(false);
    }
  };

  const dirtyCount = useMemo(() => {
    let n = 0;
    if (!sameSortedStrings(focusFields, savedSnapshot.focusFields)) n += 1;
    if (scheduleEnabled !== savedSnapshot.scheduleEnabled) n += 1;
    if (scheduleTime !== savedSnapshot.scheduleTime) n += 1;
    if (scheduleIntervalMinutes !== savedSnapshot.scheduleIntervalMinutes) n += 1;
    if (scanPrefix !== savedSnapshot.scanPrefix) n += 1;
    if (oldSourceMode !== savedSnapshot.oldSourceMode) n += 1;
    if (oldScanPrefix !== savedSnapshot.oldScanPrefix) n += 1;
    if (alerts.enabled !== savedSnapshot.alertsEnabled) n += 1;
    if (alerts.smtpHost !== savedSnapshot.smtpHost) n += 1;
    if (alerts.smtpPort !== savedSnapshot.smtpPort) n += 1;
    if (alerts.smtpUseTls !== savedSnapshot.smtpUseTls) n += 1;
    if (alerts.smtpUsername !== savedSnapshot.smtpUsername) n += 1;
    if (!sameSortedStrings(alerts.recipients, savedSnapshot.recipients)) n += 1;
    if (alerts.pairingWaitingThreshold !== savedSnapshot.pairingWaitingThreshold) n += 1;
    if (Boolean(alerts.attachSourceJson) !== savedSnapshot.attachSourceJson) n += 1;
    if (llmAssist.enabled !== savedSnapshot.llmEnabled) n += 1;
    if (llmAssist.timeoutSeconds !== savedSnapshot.llmTimeoutSeconds) n += 1;
    if (llmAssist.maxBatchSize !== savedSnapshot.llmMaxBatchSize) n += 1;
    if (llmAssist.allowFallbackExtract !== savedSnapshot.llmAllowFallbackExtract) n += 1;
    if (smtpPassword.trim().length > 0) n += 1;
    return n;
  }, [
    focusFields,
    scheduleEnabled,
    scheduleTime,
    scheduleIntervalMinutes,
    scanPrefix,
    oldSourceMode,
    oldScanPrefix,
    alerts,
    llmAssist,
    smtpPassword,
    savedSnapshot,
  ]);

  const discardChanges = () => {
    setFocusFields([...savedSnapshot.focusFields]);
    setScheduleEnabled(savedSnapshot.scheduleEnabled);
    setScheduleTime(savedSnapshot.scheduleTime);
    setScheduleIntervalMinutes(savedSnapshot.scheduleIntervalMinutes);
    setScanPrefix(savedSnapshot.scanPrefix);
    setOldSourceMode(savedSnapshot.oldSourceMode);
    setOldScanPrefix(savedSnapshot.oldScanPrefix);
    setAlerts((prev) => ({
      ...prev,
      enabled: savedSnapshot.alertsEnabled,
      smtpHost: savedSnapshot.smtpHost,
      smtpPort: savedSnapshot.smtpPort,
      smtpUseTls: savedSnapshot.smtpUseTls,
      smtpUsername: savedSnapshot.smtpUsername,
      recipients: [...savedSnapshot.recipients],
      pairingWaitingThreshold: savedSnapshot.pairingWaitingThreshold,
      attachSourceJson: savedSnapshot.attachSourceJson,
    }));
    setLlmAssist((prev) => ({
      ...prev,
      enabled: savedSnapshot.llmEnabled,
      timeoutSeconds: savedSnapshot.llmTimeoutSeconds,
      maxBatchSize: savedSnapshot.llmMaxBatchSize,
      allowFallbackExtract: savedSnapshot.llmAllowFallbackExtract,
    }));
    setSmtpPassword('');
    setRecipientError(null);
    setFieldGuardNotice(null);
    setError(null);
    setSavedNote('已还原为最近一次保存的配置。');
  };

  const toggleField = (key: string) => {
    setFieldGuardNotice(null);
    setFocusFields((prev) => {
      if (prev.includes(key)) {
        if (prev.length <= 1) {
          setFieldGuardNotice('至少需保留 1 项核心关注字段用于终验。');
          return prev;
        }
        return prev.filter((item) => item !== key);
      }
      return [...prev, key];
    });
  };

  const toggleGroupFields = (groupKeys: string[]) => {
    setFieldGuardNotice(null);
    setFocusFields((prev) => {
      const allSelected = groupKeys.every((k) => prev.includes(k));
      if (allSelected) {
        const remaining = prev.filter((k) => !groupKeys.includes(k));
        if (remaining.length === 0) {
          setFieldGuardNotice('至少需保留 1 项核心关注字段用于终验。');
          return prev;
        }
        return remaining;
      }
      const next = new Set(prev);
      for (const k of groupKeys) next.add(k);
      return Array.from(next);
    });
  };

  const addRecipient = () => {
    const value = recipientDraft.trim();
    if (!value) return;
    if (!EMAIL_RE.test(value)) {
      setRecipientError('请输入有效的电子邮箱地址（如 duty@example.com）');
      return;
    }
    setRecipientError(null);
    setAlerts((prev) => ({
      ...prev,
      recipients: prev.recipients.includes(value) ? prev.recipients : [...prev.recipients, value],
    }));
    setRecipientDraft('');
  };

  const removeRecipient = (email: string) => {
    setAlerts((prev) => ({
      ...prev,
      recipients: prev.recipients.filter((item) => item !== email),
    }));
  };

  const save = useCallback(async () => {
    if (saving || focusFields.length === 0) return;
    setSaving(true);
    setError(null);
    setSavedNote('');
    try {
      const alertsPayload: Record<string, unknown> = {
        enabled: alerts.enabled,
        smtpHost: alerts.smtpHost,
        smtpPort: alerts.smtpPort,
        smtpUseTls: alerts.smtpUseTls,
        smtpUsername: alerts.smtpUsername,
        recipients: alerts.recipients,
        pairingWaitingThreshold: alerts.pairingWaitingThreshold,
        attachSourceJson: Boolean(alerts.attachSourceJson),
      };
      if (smtpPassword.trim()) {
        alertsPayload.smtpPassword = smtpPassword;
      }
      const { response, data } = await apiJson<{
        data?: { settings?: WorkbenchSettings };
        error?: { message?: string };
      }>('/api/v1/workbench-settings', {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          focusFields,
          scheduleEnabled,
          scheduleTime,
          scheduleIntervalMinutes,
          scanPrefix,
          oldSourceMode,
          oldScanPrefix,
          alerts: alertsPayload,
          llmAssist,
        }),
      });
      if (!response.ok || !data?.data?.settings) {
        setError(data?.error?.message || '保存设置失败');
        return;
      }
      const settings = data.data.settings;
      const mergedAlerts: AlertSettings = {
        ...DEFAULT_ALERTS,
        ...settings.alerts,
        events: { ...DEFAULT_ALERTS.events, ...settings.alerts?.events },
      };
      const mergedLlm: LlmAssistSettings = {
        ...DEFAULT_LLM_ASSIST,
        ...settings.llmAssist,
      };
      const resolvedMode: 'LOCAL_DIR' | 'S3_PREFIX' =
        settings.oldSourceMode === 'S3_PREFIX' ? 'S3_PREFIX' : 'LOCAL_DIR';
      setAlerts(mergedAlerts);
      setLlmAssist(mergedLlm);
      setSmtpPassword('');
      const resolvedInterval = Math.max(
        1,
        Math.min(1440, Number(settings.scheduleIntervalMinutes ?? scheduleIntervalMinutes) || 60)
      );
      setScheduleIntervalMinutes(resolvedInterval);
      setSavedSnapshot({
        focusFields: [...settings.focusFields],
        scheduleEnabled: settings.scheduleEnabled,
        scheduleTime: settings.scheduleTime || '08:00',
        scheduleIntervalMinutes: resolvedInterval,
        scanPrefix: settings.scanPrefix || '',
        oldSourceMode: resolvedMode,
        oldScanPrefix: settings.oldScanPrefix || '',
        alertsEnabled: mergedAlerts.enabled,
        smtpHost: mergedAlerts.smtpHost,
        smtpPort: mergedAlerts.smtpPort,
        smtpUseTls: mergedAlerts.smtpUseTls,
        smtpUsername: mergedAlerts.smtpUsername,
        recipients: [...mergedAlerts.recipients],
        pairingWaitingThreshold: mergedAlerts.pairingWaitingThreshold,
        attachSourceJson: Boolean(mergedAlerts.attachSourceJson),
        llmEnabled: mergedLlm.enabled,
        llmTimeoutSeconds: mergedLlm.timeoutSeconds,
        llmMaxBatchSize: mergedLlm.maxBatchSize,
        llmAllowFallbackExtract: mergedLlm.allowFallbackExtract,
      });
      onSaved?.(settings);
      setSavedNote('设置已保存并同步，定时与告警对后续任务生效。');
    } catch (err) {
      setError(err instanceof Error ? err.message : '保存设置失败');
    } finally {
      setSaving(false);
    }
  }, [
    saving,
    focusFields,
    alerts,
    llmAssist,
    smtpPassword,
    scheduleEnabled,
    scheduleTime,
    scheduleIntervalMinutes,
    scanPrefix,
    oldSourceMode,
    oldScanPrefix,
    onSaved,
  ]);

  // Ctrl+S / Cmd+S shortcut
  const saveRef = useRef(save);
  saveRef.current = save;
  const dirtyRef = useRef(dirtyCount);
  dirtyRef.current = dirtyCount;
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') {
        e.preventDefault();
        if (dirtyRef.current > 0) {
          void saveRef.current();
        }
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, []);

  const sendTestEmail = async () => {
    setTesting(true);
    setError(null);
    setSavedNote('');
    try {
      const { response, data } = await apiJson<{
        data?: { ok?: boolean; alerts?: AlertSettings };
        error?: { message?: string };
      }>('/api/v1/workbench-settings/email-tests', {
        method: 'POST',
      });
      if (!response.ok || !data?.data?.ok) {
        if (data?.data?.alerts) {
          setAlerts({
            ...DEFAULT_ALERTS,
            ...data.data.alerts,
            events: { ...DEFAULT_ALERTS.events, ...data.data.alerts.events },
          });
        }
        setError(data?.error?.message || '测试邮件发送失败');
        return;
      }
      if (data.data.alerts) {
        setAlerts({
          ...DEFAULT_ALERTS,
          ...data.data.alerts,
          events: { ...DEFAULT_ALERTS.events, ...data.data.alerts.events },
        });
      }
      setSavedNote('测试邮件已发送，请检查收件箱。');
    } catch (err) {
      setError(err instanceof Error ? err.message : '测试邮件发送失败');
    } finally {
      setTesting(false);
    }
  };

  const reloadRules = async () => {
    const res = await apiJson<{ data?: { items?: IgnoreRule[] } }>('/api/v1/ignore-rules');
    if (res.response.ok && res.data?.data?.items) {
      setIgnoreRules(res.data.data.items);
      onIgnoreRulesChanged?.();
    }
  };

  const handleAddIgnoreRule = async (e: React.FormEvent) => {
    e.preventDefault();
    setRuleSaving(true);
    setError(null);
    try {
      const payload =
        ruleType === 'field'
          ? {
              ruleType: 'field',
              name: ruleName.trim() || `字段豁免 · ${ruleFieldKey.trim()}`,
              templatePrefix: rulePrefix.trim(),
              fieldKey: ruleFieldKey.trim(),
              reason: ruleReason.trim() || '预期合理字段变化',
            }
          : {
              ruleType: 'region',
              name: ruleName.trim() || `区域豁免 · P.${rulePage || 'ALL'}`,
              templatePrefix: rulePrefix.trim(),
              page: rulePage.trim() ? Number(rulePage) : null,
              x1: Number(ruleX1),
              y1: Number(ruleY1),
              x2: Number(ruleX2),
              y2: Number(ruleY2),
              tolerance: Number(ruleTol),
              reason: ruleReason.trim() || '坐标区域容差豁免',
            };
      const { response, data } = await apiJson<{ error?: { message?: string } }>(
        '/api/v1/ignore-rules',
        {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload),
        }
      );
      if (!response.ok) {
        throw new Error(data?.error?.message || '新增白名单规则失败');
      }
      setRuleName('');
      setRuleFieldKey('');
      setRuleReason('');
      setAddRuleOpen(false);
      await reloadRules();
    } catch (err) {
      setError(err instanceof Error ? err.message : '新增白名单规则失败');
    } finally {
      setRuleSaving(false);
    }
  };

  const handleToggleRule = async (rule: IgnoreRule) => {
    setError(null);
    const { response, data } = await apiJson<{ error?: { message?: string } }>(
      `/api/v1/ignore-rules/${rule.id}`,
      {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ enabled: !rule.enabled }),
      }
    );
    if (!response.ok) {
      setError(data?.error?.message || '切换规则状态失败');
      return;
    }
    await reloadRules();
  };

  const handleDeleteRule = async (id: string) => {
    setError(null);
    const { response, data } = await apiJson<{ error?: { message?: string } }>(
      `/api/v1/ignore-rules/${id}`,
      { method: 'DELETE' }
    );
    if (!response.ok) {
      setError(data?.error?.message || '删除白名单规则失败');
      return;
    }
    setConfirmDeleteRuleId(null);
    await reloadRules();
  };

  const openAudit = () => {
    if (onOpenAuditLogs) onOpenAuditLogs();
    else setLocalAuditOpen(true);
  };

  const normalizedQuery = fieldQuery.trim().toLowerCase();

  const isFocusedRoute = Boolean(routeSection && routeSection !== 'all');
  const effectiveShowDiagnostics = isFocusedRoute
    ? routeSection === 'diagnostics'
    : settingsTab === 'diagnostics';
  const effectiveShowFields = isFocusedRoute
    ? routeSection === 'rules'
    : settingsTab === 'all' || settingsTab === 'fields';
  const effectiveShowBatch = isFocusedRoute
    ? routeSection === 'schedules' || routeSection === 'datasources'
    : settingsTab === 'all' || settingsTab === 'batch';
  const effectiveShowWhitelist = isFocusedRoute
    ? routeSection === 'rules'
    : settingsTab === 'all' || settingsTab === 'whitelist';
  const effectiveShowAlerts = isFocusedRoute
    ? routeSection === 'alerts'
    : settingsTab === 'all' || settingsTab === 'alerts';
  const effectiveShowLlm = isFocusedRoute
    ? false
    : settingsTab === 'all' || settingsTab === 'llm';
  const hasEditableSection =
    effectiveShowFields ||
    effectiveShowBatch ||
    effectiveShowWhitelist ||
    effectiveShowAlerts ||
    effectiveShowLlm;

  const routeHeaderMeta: { title: string; subtitle?: string } = (() => {
    switch (routeSection) {
      case 'rules':
        return {
          title: '核验规则',
          subtitle: '集中治理默认关注的核心业务字段与字段/坐标区域忽略白名单，变更实时写入操作审计。',
        };
      case 'schedules':
        return {
          title: '调度管理',
          subtitle: '管理批量核验定时扫描开关、首次执行时间与执行间隔；支持前往批量任务查看运行队列与历史。',
        };
      case 'datasources':
        return {
          title: '数据源管理',
          subtitle: '维护新旧平台对象存储（S3/OBS）与本地基准目录扫描前缀配置；不回显任何明文凭证。',
        };
      case 'alerts':
        return {
          title: '告警与通知',
          subtitle: '配置 SMTP 邮件通道、收件人白名单、配对等待预警阈值与批量源 JSON 附件策略。',
        };
      case 'diagnostics':
        return {
          title: '系统诊断',
          subtitle: '实时探测 6 大活跃对比引擎能力契约与 AI 矩阵模型连通性状态。',
        };
      default:
        return {
          title: '系统设置',
          subtitle: undefined,
        };
    }
  })();

  if (loading) {
    return <p className="wb-meta">正在读取设置…</p>;
  }

  return (
    <div className="space-y-8 sm:space-y-9">
      {/* Frameless Page Header directly on optical canvas */}
      <header className="space-y-3 pt-1">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="space-y-1 min-w-0">
            <h2 className="wb-title">{routeHeaderMeta.title}</h2>
            {routeHeaderMeta.subtitle && (
              <p className="wb-body text-ink-600">{routeHeaderMeta.subtitle}</p>
            )}
          </div>
          <div className="flex items-center gap-2.5 shrink-0">
            {(routeSection === 'schedules' || routeSection === 'datasources') && onGoToBatchJobs && (
              <button
                type="button"
                onClick={onGoToBatchJobs}
                className="wb-btn-secondary"
              >
                <span>前往批量任务</span>
              </button>
            )}
            <CtaArrowButton label="查看操作审计日志" onClick={openAudit} />
          </div>
        </div>
        {!isFocusedRoute && (
          <div className="overflow-x-auto pb-1">
            <GlassRadioGroup
              ariaLabel="系统设置分区切换"
              value={settingsTab}
              onChange={(v) => setSettingsTab(v as SettingsTabId)}
              options={[
                { value: 'all', label: '全部配置' },
                { value: 'fields', label: '核验字段' },
                { value: 'batch', label: '批量调度' },
                { value: 'whitelist', label: '忽略白名单' },
                { value: 'alerts', label: '告警与推送' },
                { value: 'llm', label: 'AI 辅助' },
                { value: 'diagnostics', label: '系统诊断' },
              ]}
            />
          </div>
        )}
      </header>

      {effectiveShowDiagnostics && (
        <SystemDiagnosticsSection
          initialCapabilities={capabilities}
          capabilitiesStatus={capabilitiesStatus}
        />
      )}

      {/* Section 1: Default Focus Fields (2x2 Hairline Semantic Grid, Zero Checkmarks) */}
      {effectiveShowFields && (
      <section
        id="settings-fields"
        className="glass-panel scroll-mt-32"
        aria-label="默认关注字段"
      >
        <div className="px-6 sm:px-8 py-5 flex flex-wrap items-start justify-between gap-4">
          <div className="space-y-1.5">
            <div className="flex flex-wrap items-center gap-2.5">
              <h3 className="wb-subtitle">默认关注字段</h3>
              <span className="wb-badge wb-badge-brand wb-num">
                已选 {focusFields.length} / {CORE_FIELD_OPTIONS.length} 项
              </span>
            </div>
            <p className="wb-meta">
              作为手工归档默认勾选与批量终验重点核查字段；单次归档时仍可临时调整。
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <input
              type="text"
              value={fieldQuery}
              onChange={(e) => setFieldQuery(e.target.value)}
              placeholder="搜索字段名或标识"
              aria-label="搜索默认关注字段"
              className="wb-input h-9 w-[190px] text-[13px]"
            />
            <button
              type="button"
              onClick={() => {
                setFieldGuardNotice(null);
                setFocusFields(CORE_FIELD_OPTIONS.map((f) => f.fieldKey));
              }}
              className="wb-btn-secondary h-9 px-3 text-[13px]"
            >
              全选
            </button>
            <button
              type="button"
              onClick={() => {
                setFieldGuardNotice(null);
                setFocusFields([...CORE_SIX_FIELD_KEYS]);
              }}
              className="wb-btn-secondary h-9 px-3 text-[13px]"
            >
              仅选核心 (6)
            </button>
            <button
              type="button"
              onClick={() => {
                setFieldGuardNotice(null);
                setFocusFields(defaultCoreFieldKeys());
              }}
              className="wb-btn-ghost h-9 px-3 text-[13px]"
            >
              恢复默认
            </button>
          </div>
        </div>

        {fieldGuardNotice && (
          <div
            role="status"
            className="mx-6 sm:mx-8 mb-4 px-3.5 py-2 border border-warning-line bg-warning-soft/85 text-[13px] font-medium text-warning flex items-center gap-2"
          >
            <AlertCircle className="w-4 h-4 shrink-0" />
            <span>{fieldGuardNotice}</span>
          </div>
        )}

        {/* 2x2 Hairline Grid without nested boxes */}
        <div className="grid grid-cols-1 md:grid-cols-2 border-t border-border-strong/75">
          {FIELD_GROUPS.map((group, idx) => {
            const options = group.keys
              .map((k) => fieldOptionMap.get(k))
              .filter((o): o is NonNullable<typeof o> => Boolean(o));
            const filtered = normalizedQuery
              ? options.filter(
                  (o) =>
                    o.fieldLabel.toLowerCase().includes(normalizedQuery) ||
                    o.fieldKey.toLowerCase().includes(normalizedQuery)
                )
              : options;
            const selectedInGroup = options.filter((o) => focusFields.includes(o.fieldKey)).length;
            const allInGroupSelected = selectedInGroup === options.length;
            const borderCls = [
              idx >= 2 ? 'md:border-t md:border-border-strong/75' : '',
              idx % 2 === 1 ? 'md:border-l md:border-border-strong/75' : '',
              idx > 0 ? 'max-md:border-t max-md:border-border-strong/75' : '',
            ]
              .filter(Boolean)
              .join(' ');

            return (
              <div key={group.id} className={`px-6 sm:px-8 py-5 space-y-3.5 ${borderCls}`}>
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <span className="wb-card-title text-[14.5px] text-ink-900">
                      {group.title}
                    </span>
                    <span className="wb-num text-[12.5px] text-ink-500">
                      {selectedInGroup}/{options.length}
                    </span>
                  </div>
                  <button
                    type="button"
                    onClick={() => toggleGroupFields(group.keys)}
                    className="wb-meta text-[12.5px] text-brand-700 hover:text-brand-600 transition-colors"
                  >
                    {allInGroupSelected ? '取消本组' : '全选本组'}
                  </button>
                </div>

                {filtered.length === 0 ? (
                  <p className="wb-meta text-[12.5px] text-ink-400">当前搜索词在本组无匹配字段</p>
                ) : (
                  <div className="flex flex-wrap gap-2">
                    {filtered.map((option) => {
                      const on = focusFields.includes(option.fieldKey);
                      return (
                        <button
                          key={option.fieldKey}
                          type="button"
                          aria-pressed={on}
                          onClick={() => toggleField(option.fieldKey)}
                          className={`wb-field-chip ${on ? 'is-selected' : ''}`}
                          title={`${option.fieldLabel} (${option.fieldKey})`}
                        >
                          {option.fieldLabel}
                        </button>
                      );
                    })}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      </section>
      )}

      {/* Section 2: Batch Jobs (Linked Schedule State) */}
      {effectiveShowBatch && (
      <section
        id="settings-batch"
        className="glass-panel scroll-mt-32"
        aria-label="批量任务"
      >
        <div className="px-6 sm:px-8 py-5 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="space-y-1">
              <h3 className="wb-subtitle">批量任务</h3>
              <p className="wb-meta">
                配置每日首次执行时间与执行间隔（按当天扫描青云 <span className="wb-mono">ppf/new/mm/dd/</span> 并按对象标识去重缓存）；源 PDF 保持原位只读，比对结果写入 <span className="wb-mono">pdf-verify/</span>。
              </p>
            </div>
            <span className={`wb-badge ${scheduleEnabled ? 'wb-badge-brand' : ''}`}>
              {scheduleEnabled ? '定时已开启' : '定时已关闭'}
            </span>
          </div>

          <div className="flex flex-wrap items-center gap-4 pt-1">
            <GlassRadioGroup
              ariaLabel="定时调度开关"
              value={scheduleEnabled ? 'ON' : 'OFF'}
              onChange={(val) => setScheduleEnabled(val === 'ON')}
              options={[
                { value: 'ON', label: '定时已开启' },
                { value: 'OFF', label: '定时已关闭' },
              ]}
            />

            <label
              className={`wb-meta flex items-center gap-2.5 transition-opacity ${
                scheduleEnabled ? 'opacity-100' : 'opacity-55'
              }`}
            >
              <Clock className="w-3.5 h-3.5 text-ink-500" />
              <span>首次执行时间</span>
              <input
                type="time"
                disabled={!scheduleEnabled}
                value={scheduleTime}
                onChange={(event) => setScheduleTime(event.target.value)}
                className="wb-input wb-num h-9 px-3"
              />
            </label>

            <label
              className={`wb-meta flex items-center gap-2.5 transition-opacity ${
                scheduleEnabled ? 'opacity-100' : 'opacity-55'
              }`}
            >
              <span>执行间隔</span>
              <select
                aria-label="批量任务执行间隔"
                disabled={!scheduleEnabled}
                value={
                  SCHEDULE_INTERVAL_PRESETS.some((p) => p.value === scheduleIntervalMinutes)
                    ? String(scheduleIntervalMinutes)
                    : 'custom'
                }
                onChange={(event) => {
                  const raw = event.target.value;
                  if (raw !== 'custom') {
                    setScheduleIntervalMinutes(Number(raw));
                  }
                }}
                className="wb-input h-9 px-3 pr-8"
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
                onChange={(event) => {
                  const val = Number(event.target.value);
                  if (!Number.isNaN(val)) {
                    setScheduleIntervalMinutes(Math.max(1, Math.min(1440, Math.round(val))));
                  }
                }}
                className="wb-input wb-num h-9 w-[88px] px-2.5"
                title="执行间隔（分钟，1–1440；1440 表示每天仅执行一次）"
              />
              <span className="text-[12.5px] text-ink-500">分钟</span>
            </label>

            {scheduleEnabled ? (
              <span className="wb-badge wb-badge-brand wb-num">
                下次自动触发 · {computeNextScheduleBadge(scheduleTime, scheduleIntervalMinutes)}
              </span>
            ) : (
              <span className="wb-badge">已暂停自动触发</span>
            )}
          </div>
        </div>
      </section>
      )}

      {/* Section 3: Tolerance & Ignore Whitelist (Rules First + Collapsible Add Form + 2-Step Delete) */}
      {effectiveShowWhitelist && (
      <section
        id="settings-whitelist"
        className="glass-panel wb-sheet-pad space-y-5 scroll-mt-32"
        aria-label="容差与忽略白名单"
      >
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="space-y-1.5">
            <h3 className="wb-subtitle flex flex-wrap items-center gap-2.5">
              <span>容差与忽略白名单</span>
              <span className="wb-badge wb-badge-brand wb-num">
                {ignoreRules.filter((r) => r.enabled).length} / {ignoreRules.length} 条启用
              </span>
            </h3>
            <p className="wb-meta">
              命中的低风险差异将降级标为「已豁免」，不计入阻断/不一致判定，并保留审计追溯（高风险数值/金额/日期/比例/否定词/印章/签名/QR 不可豁免）。
            </p>
          </div>
          <button
            type="button"
            onClick={() => setAddRuleOpen((prev) => !prev)}
            aria-expanded={addRuleOpen}
            className={addRuleOpen ? 'wb-btn-secondary' : 'wb-btn-primary'}
          >
            {addRuleOpen ? <X className="w-3.5 h-3.5" /> : <Plus className="w-3.5 h-3.5" />}
            <span>{addRuleOpen ? '收起新增表单' : '新增白名单规则'}</span>
          </button>
        </div>

        {/* Collapsible Add Rule Form (On-Demand) */}
        <div
          className={`wb-collapse-panel ${addRuleOpen ? 'is-open' : ''}`}
          aria-hidden={!addRuleOpen}
        >
          <div className="wb-collapse-inner px-1 pb-1">
            <form
              onSubmit={handleAddIgnoreRule}
              className="wb-glass-well p-4 sm:p-5 space-y-4 text-[14px]"
            >
              <div className="flex flex-wrap items-center gap-3">
                <GlassRadioGroup
                  ariaLabel="忽略规则类型"
                  value={ruleType}
                  onChange={(val) => setRuleType(val)}
                  options={[
                    { value: 'field', label: '字段级忽略' },
                    { value: 'region', label: '坐标区域容差' },
                  ]}
                />
                <input
                  type="text"
                  value={ruleName}
                  onChange={(e) => setRuleName(e.target.value)}
                  placeholder="规则名称（可选）"
                  className="wb-input flex-1 min-w-[160px]"
                />
                <input
                  type="text"
                  value={rulePrefix}
                  onChange={(e) => setRulePrefix(e.target.value)}
                  placeholder="模板/险种前缀（留空=全局）"
                  className="wb-input flex-1 min-w-[170px]"
                />
              </div>

              {ruleType === 'field' ? (
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                  <input
                    type="text"
                    required={addRuleOpen}
                    value={ruleFieldKey}
                    onChange={(e) => setRuleFieldKey(e.target.value)}
                    placeholder="字段名 / 文本关键字（如 PrintTime、流水号）"
                    className="wb-input"
                  />
                  <input
                    type="text"
                    value={ruleReason}
                    onChange={(e) => setRuleReason(e.target.value)}
                    placeholder="豁免理由说明"
                    className="wb-input"
                  />
                </div>
              ) : (
                <div className="space-y-2.5">
                  <div className="grid grid-cols-2 sm:grid-cols-6 gap-2">
                    <input
                      type="number"
                      min={0}
                      value={rulePage}
                      onChange={(e) => setRulePage(e.target.value)}
                      placeholder="页码(0=全)"
                      className="wb-input wb-num"
                      title="适用页码，0 或留空为全部页面"
                    />
                    <input
                      type="number"
                      step="0.01"
                      min={0}
                      max={1}
                      value={ruleX1}
                      onChange={(e) => setRuleX1(e.target.value)}
                      placeholder="x1"
                      className="wb-input wb-num"
                      title="归一化左边界 x1 (0..1)"
                    />
                    <input
                      type="number"
                      step="0.01"
                      min={0}
                      max={1}
                      value={ruleY1}
                      onChange={(e) => setRuleY1(e.target.value)}
                      placeholder="y1"
                      className="wb-input wb-num"
                      title="归一化上边界 y1 (0..1)"
                    />
                    <input
                      type="number"
                      step="0.01"
                      min={0}
                      max={1}
                      value={ruleX2}
                      onChange={(e) => setRuleX2(e.target.value)}
                      placeholder="x2"
                      className="wb-input wb-num"
                      title="归一化右边界 x2 (0..1)"
                    />
                    <input
                      type="number"
                      step="0.01"
                      min={0}
                      max={1}
                      value={ruleY2}
                      onChange={(e) => setRuleY2(e.target.value)}
                      placeholder="y2"
                      className="wb-input wb-num"
                      title="归一化下边界 y2 (0..1)"
                    />
                    <input
                      type="number"
                      step="0.05"
                      min={0}
                      max={1}
                      value={ruleTol}
                      onChange={(e) => setRuleTol(e.target.value)}
                      placeholder="容差(0~1)"
                      className="wb-input wb-num"
                      title="区域内相似度偏差阈值 (1.0=完全忽略)"
                    />
                  </div>
                  <input
                    type="text"
                    value={ruleReason}
                    onChange={(e) => setRuleReason(e.target.value)}
                    placeholder="区域豁免理由（如：电子签章动态生成时间戳区块）"
                    className="wb-input w-full"
                  />
                </div>
              )}

              <div className="flex justify-end gap-2">
                <button
                  type="button"
                  onClick={() => setAddRuleOpen(false)}
                  className="wb-btn-ghost"
                >
                  取消
                </button>
                <button
                  type="submit"
                  disabled={ruleSaving || (ruleType === 'field' && !ruleFieldKey.trim())}
                  className="wb-btn-primary"
                >
                  {ruleSaving ? (
                    <Loader2 className="w-3.5 h-3.5 animate-spin" />
                  ) : (
                    <Plus className="w-3.5 h-3.5" />
                  )}
                  <span>确认新增规则</span>
                </button>
              </div>
            </form>
          </div>
        </div>

        {/* Active Rules Front-and-Center */}
        {ignoreRules.length === 0 ? (
          <div className="wb-glass-well px-5 py-8 text-center space-y-1.5">
            <p className="wb-meta font-medium text-ink-800">暂无容差或忽略白名单规则</p>
            <p className="wb-meta text-[13px]">
              点击右上角「新增白名单规则」配置，或在对比验证与验收台账中一键加入豁免。
            </p>
          </div>
        ) : (
          <div className="border border-border-strong/75 divide-y divide-border-subtle max-h-80 overflow-y-auto">
            {ignoreRules.map((rule) => {
              const confirming = confirmDeleteRuleId === rule.id;
              return (
                <div
                  key={rule.id}
                  className="px-4 py-3 flex flex-wrap items-center justify-between gap-3 bg-surface-0/26 hover:bg-surface-0/42 transition-colors"
                >
                  <div className="min-w-0 flex-1 space-y-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="wb-badge wb-badge-brand">
                        {rule.ruleType === 'field' ? '字段' : '区域'}
                      </span>
                      <span className="wb-card-title text-[14px] text-ink-900">{rule.name}</span>
                      {rule.templatePrefix && (
                        <span className="wb-badge wb-num">前缀：{rule.templatePrefix}</span>
                      )}
                      <span className="wb-mono text-[12.5px] text-ink-600">
                        {rule.ruleType === 'field'
                          ? `关键字：${rule.fieldKey}`
                          : `P.${rule.page || '全'} (${rule.x1?.toFixed(2)},${rule.y1?.toFixed(2)})~(${rule.x2?.toFixed(2)},${rule.y2?.toFixed(2)}) · 容差 ${rule.tolerance}`}
                      </span>
                    </div>
                    {rule.reason && <p className="wb-meta text-[13px] truncate">{rule.reason}</p>}
                  </div>
                  <div className="flex items-center gap-2 shrink-0">
                    <button
                      type="button"
                      onClick={() => void handleToggleRule(rule)}
                      className={rule.enabled ? 'wb-chip wb-chip-active' : 'wb-chip'}
                    >
                      {rule.enabled ? '已启用' : '已停用'}
                    </button>
                    {confirming ? (
                      <div className="inline-flex items-center gap-1.5">
                        <button
                          type="button"
                          onClick={() => void handleDeleteRule(rule.id)}
                          className="wb-btn-danger h-8 px-2.5 text-[12px]"
                        >
                          确认删除?
                        </button>
                        <button
                          type="button"
                          onClick={() => setConfirmDeleteRuleId(null)}
                          className="wb-btn-ghost h-8 px-2 text-[12px]"
                        >
                          取消
                        </button>
                      </div>
                    ) : (
                      <button
                        type="button"
                        onClick={() => setConfirmDeleteRuleId(rule.id)}
                        className="wb-btn-danger-ghost h-8 px-2.5 text-[12px]"
                        title="删除规则"
                      >
                        删除
                      </button>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </section>
      )}

      {/* Section 4: Alerts & Push (Default Expanded Smooth Accordion + Smart Validation) */}
      {effectiveShowAlerts && (
      <section
        id="settings-alerts"
        className="glass-panel wb-sheet-pad scroll-mt-32"
        aria-label="告警与推送"
      >
        <button
          type="button"
          onClick={() => setAlertsExpanded((prev) => !prev)}
          aria-expanded={alertsExpanded}
          aria-controls="settings-alerts-panel"
          className="w-full flex flex-wrap items-start justify-between gap-3 text-left rounded-none p-1 -m-1 transition-colors hover:bg-surface-0/24 outline-none focus-visible:shadow-[var(--wb-focus)]"
        >
          <div className="space-y-1 min-w-0 flex-1">
            <h3 className="wb-subtitle">告警与推送</h3>
            <p className="wb-meta leading-[1.68]">
              开启后，系统按 P1/P2/P3 级别自动推送值班邮件。发件人使用 SMTP 账号，无需单独填写。投递记录写入操作审计。
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2 shrink-0 pt-0.5">
            <span className={`wb-badge ${alerts.enabled ? 'wb-badge-brand' : ''}`}>
              {alerts.enabled ? '自动告警已开启' : '自动告警已关闭'}
            </span>
            <span className="wb-badge wb-num">
              收件人 {alerts.recipients.length} 人
            </span>
            {alerts.attachSourceJson && (
              <span className="wb-badge wb-badge-brand">附带源 JSON</span>
            )}
            {alerts.lastResult && (
              <span
                className={`wb-badge ${
                  alerts.lastResult.ok ? 'wb-badge-success' : 'wb-badge-danger'
                }`}
              >
                最近发送：{alerts.lastResult.ok ? '成功' : '失败'}
              </span>
            )}
            <span className="wb-btn-secondary h-8 px-2.5 text-[12px] inline-flex items-center gap-1 pointer-events-none">
              <span>{alertsExpanded ? '收起' : '展开配置'}</span>
              <ChevronDown
                className={`w-3.5 h-3.5 transition-transform duration-200 ${
                  alertsExpanded ? 'rotate-180' : ''
                }`}
              />
            </span>
          </div>
        </button>

        <div
          id="settings-alerts-panel"
          className={`wb-collapse-panel ${alertsExpanded ? 'is-open' : ''}`}
          aria-hidden={!alertsExpanded}
        >
          <div className="wb-collapse-inner space-y-5 px-2 pb-2 pt-5">
            <div className="flex flex-wrap items-center gap-3.5">
              <GlassRadioGroup
                ariaLabel="自动邮件告警开关"
                value={alerts.enabled ? 'ON' : 'OFF'}
                onChange={(val) => setAlerts((prev) => ({ ...prev, enabled: val === 'ON' }))}
                options={[
                  { value: 'ON', label: '自动告警：开启' },
                  { value: 'OFF', label: '自动告警：关闭' },
                ]}
              />
              <GlassRadioGroup
                ariaLabel="SMTP STARTTLS 开关"
                value={alerts.smtpUseTls ? 'ON' : 'OFF'}
                onChange={(val) => setAlerts((prev) => ({ ...prev, smtpUseTls: val === 'ON' }))}
                options={[
                  { value: 'ON', label: 'STARTTLS 开' },
                  { value: 'OFF', label: 'STARTTLS 关' },
                ]}
              />
              <GlassRadioGroup
                ariaLabel="批量对比邮件附带完整源 JSON 开关"
                value={alerts.attachSourceJson ? 'ON' : 'OFF'}
                onChange={(val) =>
                  setAlerts((prev) => ({ ...prev, attachSourceJson: val === 'ON' }))
                }
                options={[
                  { value: 'ON', label: '源 JSON 附件：开启' },
                  { value: 'OFF', label: '源 JSON 附件：关闭' },
                ]}
              />
            </div>

            {!alerts.enabled && (
              <div
                role="status"
                className="wb-glass-well px-4 py-2.5 text-[13px] text-ink-600 flex items-center gap-2"
              >
                <AlertCircle className="w-4 h-4 text-ink-500 shrink-0" />
                <span>自动告警已关闭，仍可预先配置 SMTP 参数与值班收件人。</span>
              </div>
            )}

            <div
              className={`space-y-5 transition-opacity duration-200 ${
                alerts.enabled ? 'opacity-100' : 'opacity-75'
              }`}
            >
              <div className="grid gap-4 md:grid-cols-2">
                <label className="block min-w-0 space-y-2">
                  <span className="wb-meta text-ink-900 font-medium block">SMTP 主机</span>
                  <input
                    type="text"
                    value={alerts.smtpHost}
                    onChange={(event) =>
                      setAlerts((prev) => ({ ...prev, smtpHost: event.target.value }))
                    }
                    placeholder="smtp.example.com"
                    className="wb-input box-border w-full"
                  />
                </label>
                <label className="block min-w-0 space-y-2">
                  <span className="wb-meta text-ink-900 font-medium block">端口</span>
                  <input
                    type="number"
                    value={alerts.smtpPort}
                    onChange={(event) =>
                      setAlerts((prev) => ({
                        ...prev,
                        smtpPort: Number(event.target.value) || 465,
                      }))
                    }
                    className="wb-input wb-num box-border w-full"
                  />
                </label>
                <label className="block min-w-0 space-y-2">
                  <span className="wb-meta text-ink-900 font-medium block">SMTP 账号（兼发件邮箱）</span>
                  <input
                    type="email"
                    value={alerts.smtpUsername}
                    onChange={(event) =>
                      setAlerts((prev) => ({ ...prev, smtpUsername: event.target.value }))
                    }
                    placeholder="notify@example.com"
                    className="wb-input box-border w-full"
                    autoComplete="off"
                  />
                </label>
                <label className="block min-w-0 space-y-2">
                  <span className="wb-meta text-ink-900 font-medium block">SMTP 密码</span>
                  <div className="relative min-w-0">
                    <input
                      type={showSmtpPassword ? 'text' : 'password'}
                      value={smtpPassword}
                      onChange={(event) => setSmtpPassword(event.target.value)}
                      placeholder={
                        alerts.smtpPasswordSet ? '已保存，留空则不修改' : '输入 SMTP 密码'
                      }
                      className="wb-input wb-input-with-action box-border w-full"
                      autoComplete="new-password"
                    />
                    <button
                      type="button"
                      onClick={() => setShowSmtpPassword((v) => !v)}
                      aria-label={showSmtpPassword ? '隐藏 SMTP 密码' : '显示 SMTP 密码'}
                      title={showSmtpPassword ? '隐藏密码' : '显示密码'}
                      className="absolute right-2 top-1/2 -translate-y-1/2 grid size-7 place-items-center rounded-[3px] text-ink-500 hover:text-ink-900 hover:bg-surface-0/45 transition-colors"
                    >
                      {showSmtpPassword ? (
                        <EyeOff className="w-4 h-4" />
                      ) : (
                        <Eye className="w-4 h-4" />
                      )}
                    </button>
                  </div>
                </label>
              </div>

              <div className="grid grid-cols-1 md:grid-cols-[240px_minmax(0,1fr)] gap-4 items-start">
                <label className="block min-w-0 space-y-2">
                  <span className="wb-meta text-ink-900 font-medium block">待配对积压阈值</span>
                  <input
                    type="number"
                    min={1}
                    max={1000}
                    value={alerts.pairingWaitingThreshold}
                    onChange={(event) =>
                      setAlerts((prev) => ({
                        ...prev,
                        pairingWaitingThreshold: Math.max(
                          1,
                          Math.min(1000, Number(event.target.value) || 10)
                        ),
                      }))
                    }
                    className="wb-input wb-num box-border w-full"
                  />
                  <span className="wb-meta block">全局 WAITING_PAIR 达到该数量时发 P2 关注邮件。</span>
                </label>

                <div className="min-w-0 space-y-2">
                  <span className="wb-meta text-ink-900 font-medium block">值班收件人</span>
                  <div className="flex items-center gap-2 min-w-0">
                    <input
                      type="email"
                      value={recipientDraft}
                      onChange={(event) => {
                        setRecipientDraft(event.target.value);
                        if (recipientError) setRecipientError(null);
                      }}
                      onKeyDown={(event) => {
                        if (event.key === 'Enter') {
                          event.preventDefault();
                          addRecipient();
                        }
                      }}
                      placeholder="输入邮箱后按回车或点击添加，如 name@example.com"
                      className={`wb-input box-border min-w-0 flex-1 ${
                        recipientError ? 'wb-input-error' : ''
                      }`}
                    />
                    <button type="button" className="wb-btn-secondary shrink-0" onClick={addRecipient}>
                      添加
                    </button>
                  </div>
                  {recipientError && (
                    <p role="alert" className="text-[12.5px] font-medium text-danger">
                      {recipientError}
                    </p>
                  )}
                  <div className="flex flex-wrap gap-1.5 pt-0.5">
                    {alerts.recipients.length === 0 ? (
                      <p className="wb-meta">还没有收件人，添加至少 1 位后可发送测试邮件。</p>
                    ) : (
                      alerts.recipients.map((email) => (
                        <span
                          key={email}
                          className="wb-chip wb-chip-active wb-data pr-1.5 gap-1.5"
                        >
                          <span>{email}</span>
                          <button
                            type="button"
                            onClick={() => removeRecipient(email)}
                            aria-label={`移除收件人 ${email}`}
                            title="点击移除"
                            className="grid size-5 place-items-center rounded-[2px] text-brand-700 hover:bg-brand-200/60"
                          >
                            <X className="w-3 h-3" />
                          </button>
                        </span>
                      ))
                    )}
                  </div>
                </div>
              </div>
            </div>

            <div className="wb-glass-well p-4 space-y-1.5">
              <span className="wb-meta text-ink-900 font-semibold">系统自动识别并推送</span>
              <ul className="wb-meta list-disc space-y-1 pl-5">
                {AUTO_ALERT_HINTS.map((hint) => (
                  <li key={hint}>{hint}</li>
                ))}
              </ul>
            </div>

            {alerts.attachSourceJson && (
              <BatchEmailAttachmentSummaryCard
                attachSourceJson={alerts.attachSourceJson}
                expectedJobId={previewJobId}
                summary={attachmentSummary}
                loading={attachmentLoading}
                error={attachmentError}
                jobs={recentBatchJobs}
                onSelectJobId={(jobId) => {
                  setPreviewJobId(jobId);
                  void loadAttachmentSummary(jobId);
                }}
                onRefresh={() => {
                  if (previewJobId) void loadAttachmentSummary(previewJobId);
                }}
                onSendBatchEmail={previewJobId ? () => void sendBatchEmailWithAttachment() : undefined}
                sending={batchMailSending}
                sendNote={batchMailNote}
                sendError={batchMailError}
                disableSendReason={
                  alerts.recipients.length === 0
                    ? '请先添加至少 1 位值班收件人并保存配置后再推送批量邮件'
                    : null
                }
              />
            )}

            {alerts.lastResult && (
              <p
                className={`wb-data text-[13px] font-medium ${
                  alerts.lastResult.ok ? 'text-ink-700' : 'text-danger'
                }`}
              >
                最近发送：{alerts.lastResult.ok ? '成功' : '失败'}
                {alerts.lastResult.level ? ` · ${alerts.lastResult.level}` : ''}
                {alerts.lastResult.category ? ` · ${alerts.lastResult.category}` : ''}
                {' · '}
                {alerts.lastResult.message}
                {alerts.lastResult.attachment?.filename
                  ? ` · 附件 ${alerts.lastResult.attachment.filename}`
                  : ''}
                {alerts.lastResult.jobId ? ` · ${alerts.lastResult.jobId}` : ''}
                {alerts.lastResult.at ? ` · ${alerts.lastResult.at}` : ''}
              </p>
            )}

            <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
              <div className="flex flex-wrap items-center gap-3">
                <button
                  type="button"
                  className="wb-btn-secondary"
                  onClick={() => void sendTestEmail()}
                  disabled={testing || saving || alerts.recipients.length === 0}
                  title={
                    alerts.recipients.length === 0
                      ? '请先添加至少 1 位值班收件人后再发送测试邮件'
                      : '向已配置的值班收件人发送测试邮件'
                  }
                >
                  {testing ? '发送中…' : '发送测试邮件'}
                </button>
                {alerts.recipients.length === 0 && (
                  <span className="wb-meta text-[12.5px]">
                    需先添加至少 1 位值班收件人方可测试发送
                  </span>
                )}
              </div>
              <CtaArrowButton label="查看投递审计" onClick={openAudit} />
            </div>
          </div>
        </div>
      </section>
      )}

      {/* Section 5: Default-On Guardrailed Batch LLM Assist */}
      {effectiveShowLlm && (
      <section
        id="settings-llm-assist"
        className="glass-panel scroll-mt-32"
        aria-label="Batch LLM 辅助分析"
      >
        <div className="px-6 sm:px-8 py-5 flex flex-wrap items-start justify-between gap-4 border-b border-border-subtle">
          <div className="space-y-1.5">
            <div className="flex flex-wrap items-center gap-2.5">
              <h3 className="wb-subtitle">Batch LLM 辅助分析</h3>
              <span className={`wb-badge ${llmAssist.enabled ? 'wb-badge-brand' : ''}`}>
                {llmAssist.enabled ? '默认开启（只读建议）' : '已全局关闭'}
              </span>
            </div>
            <p className="wb-meta">
              仅提供只读辅助摘要与建议，不删除/降级任何确定性差异，不修改最终裁定（Deterministic-First）。
            </p>
          </div>

          <button
            type="button"
            role="switch"
            aria-checked={llmAssist.enabled}
            onClick={() => setLlmAssist((prev) => ({ ...prev, enabled: !prev.enabled }))}
            className={`wb-switch ${llmAssist.enabled ? 'is-on' : ''}`}
          >
            <span className="wb-switch-knob" aria-hidden="true" />
            <span>{llmAssist.enabled ? '已启用' : '已关闭'}</span>
          </button>
        </div>

        <div className="px-6 sm:px-8 py-5 grid grid-cols-1 sm:grid-cols-3 gap-4">
          <label className="space-y-1.5 block">
            <span className="wb-meta block">单次调用超时（秒，1–120）</span>
            <input
              type="number"
              min={1}
              max={120}
              value={llmAssist.timeoutSeconds}
              onChange={(e) =>
                setLlmAssist((prev) => ({
                  ...prev,
                  timeoutSeconds: Math.max(1, Math.min(120, Number(e.target.value) || 30)),
                }))
              }
              className="wb-input h-9 w-full px-3 wb-num text-[13.5px]"
            />
          </label>
          <label className="space-y-1.5 block">
            <span className="wb-meta block">核心矩阵行数上限（1–50）</span>
            <input
              type="number"
              min={1}
              max={50}
              value={llmAssist.maxBatchSize}
              onChange={(e) =>
                setLlmAssist((prev) => ({
                  ...prev,
                  maxBatchSize: Math.max(1, Math.min(50, Number(e.target.value) || 12)),
                }))
              }
              className="wb-input h-9 w-full px-3 wb-num text-[13.5px]"
            />
          </label>
          <label className="space-y-1.5 block">
            <span className="wb-meta block">缺失字段补抽</span>
            <button
              type="button"
              role="switch"
              aria-checked={llmAssist.allowFallbackExtract}
              disabled
              className={`wb-switch ${llmAssist.allowFallbackExtract ? 'is-on' : ''}`}
            >
              <span className="wb-switch-knob" aria-hidden="true" />
              <span>已暂停</span>
            </button>
          </label>
        </div>
      </section>
      )}

      {settingsTab === 'all' && (
        <SystemDiagnosticsSection
          initialCapabilities={capabilities}
          capabilitiesStatus={capabilitiesStatus}
        />
      )}

      {/* Global Sticky Bottom Dirty-State Save Bar (hidden on read-only diagnostics view) */}
      {hasEditableSection && (
      <div
        role="region"
        aria-label="设置保存状态条"
        className={`wb-settings-savebar px-5 sm:px-6 py-3.5 flex flex-wrap items-center justify-between gap-3 ${
          dirtyCount > 0 ? 'is-dirty' : ''
        }`}
      >
        <div className="min-w-0 flex flex-wrap items-center gap-2.5">
          {error ? (
            <span role="alert" className="text-[13px] font-medium text-danger">
              {error}
            </span>
          ) : dirtyCount > 0 ? (
            <>
              <span className="wb-badge wb-badge-brand wb-num">
                有 {dirtyCount} 项未保存更改
              </span>
              <span className="wb-meta text-[13px] hidden sm:inline">
                按 <kbd className="wb-kbd">Ctrl+S</kbd> / <kbd className="wb-kbd">⌘+S</kbd> 快捷保存
              </span>
            </>
          ) : savedNote ? (
            <span className="wb-meta text-success font-medium">{savedNote}</span>
          ) : (
            <span className="wb-meta text-[13px]">当前配置已同步</span>
          )}
        </div>

        <div className="flex items-center gap-2.5 shrink-0">
          {dirtyCount > 0 && (
            <button
              type="button"
              onClick={discardChanges}
              disabled={saving}
              className="wb-btn-secondary"
            >
              <RotateCcw className="w-3.5 h-3.5" />
              <span>放弃更改</span>
            </button>
          )}
          <button
            type="button"
            className="wb-btn-primary"
            onClick={() => void save()}
            disabled={saving || focusFields.length === 0 || dirtyCount === 0}
          >
            {saving && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
            <span>{saving ? '保存中…' : '保存设置'}</span>
          </button>
        </div>
      </div>
      )}

      {!onOpenAuditLogs && (
        <AuditLogsModal open={localAuditOpen} onClose={() => setLocalAuditOpen(false)} />
      )}
    </div>
  );
}

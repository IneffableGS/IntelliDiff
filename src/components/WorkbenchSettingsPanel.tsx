import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertCircle,
  ChevronDown,
  Eye,
  EyeOff,
  Loader2,
  RotateCcw,
  ShieldCheck,
  X,
} from 'lucide-react';
import { IgnoreRule } from '../types/contract';
import { BatchEmailAttachmentSummary, BatchJob } from '../types/batch';
import { apiJson } from '../utils/api';
import { CORE_FIELD_OPTIONS, defaultCoreFieldKeys } from '../utils/coreFields';
import { isProtectedFieldKey } from '../utils/ignoreRules';
import { AuditLogsModal } from './AuditLogsModal';
import { BatchEmailAttachmentSummaryCard } from './BatchEmailAttachmentSummaryCard';
import { GlassRadioGroup } from './GlassRadioGroup';
import { CtaArrowButton } from './CtaArrowButton';
import { IgnoreRulesSection } from './IgnoreRulesSection';
import { SystemDiagnosticsSection } from './SystemDiagnosticsSection';
import { SystemSettingsHub } from './SystemSettingsHub';
import { BatchSchedulesPanel } from './BatchSchedulesPanel';
import { DatasourcesPanel } from './DatasourcesPanel';
import type { PlatformCapabilitiesResponse } from '../types/unifiedCompare';
import type { SettingsRouteSection } from '../workbenchRoutes';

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
  pushEmails: string[];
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
  fileRetentionDays?: number;
  llmAssist?: LlmAssistSettings;
  updatedAt: string;
}

interface WorkbenchSettingsPanelProps {
  onSaved?: (settings: WorkbenchSettings) => void;
  onAdminTokenStatus?: (required: boolean) => void;
  onOpenAuditLogs?: () => void;
  onGoToBatchJobs?: () => void;
  onIgnoreRulesChanged?: () => void;
  onNavigatePath?: (path: string) => void;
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
  pushEmails: string[];
  pairingWaitingThreshold: number;
  attachSourceJson: boolean;
  fileRetentionDays: number;
  llmEnabled: boolean;
  llmTimeoutSeconds: number;
  llmMaxBatchSize: number;
  llmMaxConcurrency: number;
  llmMaxRetries: number;
  llmTokenBudget: number;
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
  pushEmails: [],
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
    scheduleTime: '11:30,16:30',
    scheduleIntervalMinutes: 1440,
    scanPrefix: '',
    oldSourceMode: 'LOCAL_DIR',
    oldScanPrefix: '',
    alertsEnabled: false,
    smtpHost: '',
    smtpPort: 465,
    smtpUseTls: true,
    smtpUsername: '',
    recipients: [],
    pushEmails: [],
    pairingWaitingThreshold: 10,
    attachSourceJson: false,
    fileRetentionDays: 7,
    llmEnabled: DEFAULT_LLM_ASSIST.enabled,
    llmTimeoutSeconds: DEFAULT_LLM_ASSIST.timeoutSeconds,
    llmMaxBatchSize: DEFAULT_LLM_ASSIST.maxBatchSize,
    llmMaxConcurrency: DEFAULT_LLM_ASSIST.maxConcurrency,
    llmMaxRetries: DEFAULT_LLM_ASSIST.maxRetries,
    llmTokenBudget: DEFAULT_LLM_ASSIST.tokenBudget,
    llmAllowFallbackExtract: DEFAULT_LLM_ASSIST.allowFallbackExtract,
  };
}

export function WorkbenchSettingsPanel({
  onSaved,
  onAdminTokenStatus,
  onOpenAuditLogs,
  onGoToBatchJobs,
  onIgnoreRulesChanged,
  onNavigatePath,
  capabilities,
  capabilitiesStatus,
  routeSection = null,
}: WorkbenchSettingsPanelProps) {
  const [fileRetentionDays, setFileRetentionDays] = useState<number>(7);
  const [settingsUpdatedAt, setSettingsUpdatedAt] = useState<string>('');
  const [focusFields, setFocusFields] = useState<string[]>(() => defaultCoreFieldKeys());
  const [fieldQuery, setFieldQuery] = useState('');
  const [fieldGuardNotice, setFieldGuardNotice] = useState<string | null>(null);

  const [scheduleEnabled, setScheduleEnabled] = useState(false);
  const [scheduleTime, setScheduleTime] = useState('11:30,16:30');
  const [scheduleIntervalMinutes, setScheduleIntervalMinutes] = useState(1440);
  const [scanPrefix, setScanPrefix] = useState('');
  const [oldSourceMode, setOldSourceMode] = useState<'LOCAL_DIR' | 'S3_PREFIX'>('LOCAL_DIR');
  const [oldScanPrefix, setOldScanPrefix] = useState('');

  const [alerts, setAlerts] = useState<AlertSettings>(DEFAULT_ALERTS);
  const [llmAssist, setLlmAssist] = useState<LlmAssistSettings>(DEFAULT_LLM_ASSIST);
  const [smtpPassword, setSmtpPassword] = useState('');
  const [showSmtpPassword, setShowSmtpPassword] = useState(false);
  const [recipientDraft, setRecipientDraft] = useState('');
  const [recipientError, setRecipientError] = useState<string | null>(null);
  const [pushEmailDraft, setPushEmailDraft] = useState('');
  const [pushEmailError, setPushEmailError] = useState<string | null>(null);

  const [ignoreRules, setIgnoreRules] = useState<IgnoreRule[]>([]);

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
          Math.min(1440, Number(settings.scheduleIntervalMinutes ?? 1440) || 1440)
        );
        setFocusFields(settings.focusFields);
        setScheduleEnabled(settings.scheduleEnabled);
        setScheduleTime(settings.scheduleTime || '11:30,16:30');
        setScheduleIntervalMinutes(resolvedInterval);
        setScanPrefix(settings.scanPrefix || '');
        setOldSourceMode(resolvedMode);
        setOldScanPrefix(settings.oldScanPrefix || '');
        const resolvedRetention = Math.max(
          0,
          Math.min(365, Number(settings.fileRetentionDays ?? 7) || 0)
        );
        setFileRetentionDays(resolvedRetention);
        setSettingsUpdatedAt(settings.updatedAt || '');
        setAlerts(mergedAlerts);
        setLlmAssist(mergedLlm);
        setSavedSnapshot({
          focusFields: [...settings.focusFields],
          scheduleEnabled: settings.scheduleEnabled,
          scheduleTime: settings.scheduleTime || '11:30,16:30',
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
          pushEmails: [...(mergedAlerts.pushEmails || [])],
          pairingWaitingThreshold: mergedAlerts.pairingWaitingThreshold,
          attachSourceJson: Boolean(mergedAlerts.attachSourceJson),
          fileRetentionDays: resolvedRetention,
          llmEnabled: mergedLlm.enabled,
          llmTimeoutSeconds: mergedLlm.timeoutSeconds,
          llmMaxBatchSize: mergedLlm.maxBatchSize,
          llmMaxConcurrency: mergedLlm.maxConcurrency,
          llmMaxRetries: mergedLlm.maxRetries,
          llmTokenBudget: mergedLlm.tokenBudget,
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
    if (!sameSortedStrings(alerts.pushEmails || [], savedSnapshot.pushEmails)) n += 1;
    if (alerts.pairingWaitingThreshold !== savedSnapshot.pairingWaitingThreshold) n += 1;
    if (Boolean(alerts.attachSourceJson) !== savedSnapshot.attachSourceJson) n += 1;
    if (fileRetentionDays !== savedSnapshot.fileRetentionDays) n += 1;
    if (llmAssist.enabled !== savedSnapshot.llmEnabled) n += 1;
    if (llmAssist.timeoutSeconds !== savedSnapshot.llmTimeoutSeconds) n += 1;
    if (llmAssist.maxBatchSize !== savedSnapshot.llmMaxBatchSize) n += 1;
    if (llmAssist.maxConcurrency !== savedSnapshot.llmMaxConcurrency) n += 1;
    if (llmAssist.maxRetries !== savedSnapshot.llmMaxRetries) n += 1;
    if (llmAssist.tokenBudget !== savedSnapshot.llmTokenBudget) n += 1;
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
    fileRetentionDays,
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
      pushEmails: [...savedSnapshot.pushEmails],
      pairingWaitingThreshold: savedSnapshot.pairingWaitingThreshold,
      attachSourceJson: savedSnapshot.attachSourceJson,
    }));
    setFileRetentionDays(savedSnapshot.fileRetentionDays);
    setLlmAssist((prev) => ({
      ...prev,
      enabled: savedSnapshot.llmEnabled,
      timeoutSeconds: savedSnapshot.llmTimeoutSeconds,
      maxBatchSize: savedSnapshot.llmMaxBatchSize,
      maxConcurrency: savedSnapshot.llmMaxConcurrency,
      maxRetries: savedSnapshot.llmMaxRetries,
      tokenBudget: savedSnapshot.llmTokenBudget,
      allowFallbackExtract: savedSnapshot.llmAllowFallbackExtract,
    }));
    setSmtpPassword('');
    setRecipientError(null);
    setPushEmailError(null);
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

  const addPushEmail = () => {
    const value = pushEmailDraft.trim().toLowerCase();
    if (!value) return;
    if (!EMAIL_RE.test(value)) {
      setPushEmailError('请输入有效的电子邮箱地址（如 report@ruiinsurance.com）');
      return;
    }
    setPushEmailError(null);
    setAlerts((prev) => {
      const current = prev.pushEmails || [];
      return {
        ...prev,
        pushEmails: current.includes(value) ? current : [...current, value],
      };
    });
    setPushEmailDraft('');
  };

  const removePushEmail = (email: string) => {
    setAlerts((prev) => ({
      ...prev,
      pushEmails: (prev.pushEmails || []).filter((item) => item !== email),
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
        pushEmails: alerts.pushEmails || [],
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
          fileRetentionDays,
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
        Math.min(1440, Number(settings.scheduleIntervalMinutes ?? scheduleIntervalMinutes) || 1440)
      );
      const resolvedRetention = Math.max(
        0,
        Math.min(365, Number(settings.fileRetentionDays ?? fileRetentionDays) || 0)
      );
      setFileRetentionDays(resolvedRetention);
      setSettingsUpdatedAt(settings.updatedAt || '');
      setScheduleIntervalMinutes(resolvedInterval);
      setSavedSnapshot({
        focusFields: [...settings.focusFields],
        scheduleEnabled: settings.scheduleEnabled,
        scheduleTime: settings.scheduleTime || '11:30,16:30',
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
        pushEmails: [...(mergedAlerts.pushEmails || [])],
        pairingWaitingThreshold: mergedAlerts.pairingWaitingThreshold,
        attachSourceJson: Boolean(mergedAlerts.attachSourceJson),
        fileRetentionDays: resolvedRetention,
        llmEnabled: mergedLlm.enabled,
        llmTimeoutSeconds: mergedLlm.timeoutSeconds,
        llmMaxBatchSize: mergedLlm.maxBatchSize,
        llmMaxConcurrency: mergedLlm.maxConcurrency,
        llmMaxRetries: mergedLlm.maxRetries,
        llmTokenBudget: mergedLlm.tokenBudget,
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
    fileRetentionDays,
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

  const reloadRules = useCallback(async () => {
    const res = await apiJson<{ data?: { items?: IgnoreRule[] } }>('/api/v1/ignore-rules');
    if (res.response.ok && res.data?.data?.items) {
      setIgnoreRules(res.data.data.items);
      onIgnoreRulesChanged?.();
    }
  }, [onIgnoreRulesChanged]);

  const openAudit = () => {
    if (onOpenAuditLogs) onOpenAuditLogs();
    else setLocalAuditOpen(true);
  };

  const normalizedQuery = fieldQuery.trim().toLowerCase();

  const isGeneralHub = !routeSection || routeSection === 'all';
  const effectiveShowDiagnostics = routeSection === 'diagnostics';
  const effectiveShowFields = routeSection === 'rules';
  const effectiveShowSchedule = routeSection === 'schedules';
  const effectiveShowDatasources = routeSection === 'datasources';
  const effectiveShowWhitelist = routeSection === 'rules';
  const effectiveShowAlerts = routeSection === 'alerts';
  const hasEditableSection =
    isGeneralHub ||
    effectiveShowFields ||
    effectiveShowSchedule ||
    effectiveShowDatasources ||
    effectiveShowAlerts;

  const routeHeaderMeta: { title: string; subtitle?: string } = (() => {
    switch (routeSection) {
      case 'rules':
        return {
          title: '核验规则',
          subtitle:
            '集中治理 PDF 单份核验、验收台账与批量跑批默认关注的核心业务字段及字段/坐标区域忽略白名单，变更实时写入操作审计。',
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
          subtitle:
            '统一治理全局 AI 推理护栏、本地文件留存与缓存清理策略及个人工作台默认偏好；核验规则、数据源、调度与告警已归口至各自专页。',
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
      </header>

      {isGeneralHub && (
        <SystemSettingsHub
          focusFields={focusFields}
          ignoreRules={ignoreRules}
          scheduleEnabled={scheduleEnabled}
          scheduleTime={scheduleTime}
          scheduleIntervalMinutes={scheduleIntervalMinutes}
          oldSourceMode={oldSourceMode}
          scanPrefix={scanPrefix}
          oldScanPrefix={oldScanPrefix}
          alerts={alerts}
          llmAssist={llmAssist}
          onChangeLlmAssist={setLlmAssist}
          fileRetentionDays={fileRetentionDays}
          onChangeFileRetentionDays={setFileRetentionDays}
          updatedAt={settingsUpdatedAt}
          capabilities={capabilities}
          capabilitiesStatus={capabilitiesStatus}
          onNavigatePath={onNavigatePath}
          onOpenAuditLogs={openAudit}
        />
      )}

      {effectiveShowDiagnostics && (
        <SystemDiagnosticsSection
          initialCapabilities={capabilities}
          capabilitiesStatus={capabilitiesStatus}
        />
      )}

      {/* 4-Cell KPI Overview Strip on dedicated Rules route (Parity with PDF & Multi-Format pages) */}
      {routeSection === 'rules' && (() => {
        const enabledRules = ignoreRules.filter((r) => r.enabled).length;
        const fieldRulesCount = ignoreRules.filter((r) => r.ruleType === 'field').length;
        const regionRulesCount = ignoreRules.filter((r) => r.ruleType === 'region').length;
        const coreSixSelected = CORE_SIX_FIELD_KEYS.filter((k) => focusFields.includes(k)).length;
        return (
          <section className="glass-panel rounded-none" aria-label="核验规则概览">
            <div className="wb-hairline-grid grid-cols-2 lg:grid-cols-4">
              <div className="wb-hairline-cell px-5 py-4 space-y-1">
                <div className="wb-meta">默认关注字段</div>
                <div className="wb-kpi-value wb-num text-[21px] text-ink-900">
                  {focusFields.length}
                  <span className="wb-meta font-normal ml-1.5">/ {CORE_FIELD_OPTIONS.length} 项</span>
                </div>
                <div className="wb-meta wb-num text-[12px]">
                  含核心 6 项中的 {coreSixSelected} 项
                </div>
              </div>

              <div className="wb-hairline-cell px-5 py-4 space-y-1">
                <div className="wb-meta">容差与忽略白名单</div>
                <div className="wb-kpi-value wb-num text-[21px] text-ink-900">
                  {enabledRules}
                  <span className="wb-meta font-normal ml-1.5">/ {ignoreRules.length} 条启用</span>
                </div>
                <div className="wb-meta wb-num text-[12px]">
                  字段级 {fieldRulesCount} · 坐标区域 {regionRulesCount}
                </div>
              </div>

              <div className="wb-hairline-cell px-5 py-4 space-y-1">
                <div className="wb-meta">高风险硬护栏</div>
                <div className="wb-kpi-value text-[18px] text-ink-900 flex items-center gap-1.5">
                  <ShieldCheck className="w-4 h-4 text-success shrink-0" />
                  <span>Fail-Closed 生效</span>
                </div>
                <div className="wb-meta text-[12px]">
                  11 类金额/日期/印章/极性差异不可豁免
                </div>
              </div>

              <div className="wb-hairline-cell px-5 py-4 space-y-1">
                <div className="wb-meta">保存与生效机制</div>
                <div className="text-[14px] font-semibold text-ink-900 pt-0.5">
                  分区独立生效
                </div>
                <div className="wb-meta text-[12px]">
                  关注字段需底部保存 · 白名单即时生效
                </div>
              </div>
            </div>
          </section>
        );
      })()}

      {/* Section 1: Default Focus Fields (2x2 Hairline Semantic Grid, Zero Checkmarks) */}
      {effectiveShowFields && (
      <section
        id="settings-fields"
        className="glass-panel rounded-none scroll-mt-32"
        aria-label="默认关注字段"
      >
        <div className="px-6 sm:px-8 py-5 flex flex-wrap items-start justify-between gap-4">
          <div className="space-y-1.5">
            <div className="flex flex-wrap items-center gap-2.5">
              <h3 className="wb-subtitle">默认关注字段</h3>
              <span className="wb-badge wb-badge-brand wb-num">
                已选 {focusFields.length} / {CORE_FIELD_OPTIONS.length} 项
              </span>
              <span className="wb-badge">修改后需点击底部保存</span>
            </div>
            <p className="wb-meta">
              作用于 PDF 单份核验、验收台账归档与批量跑批重点核查；取消勾选不会解除高风险硬护栏，单次归档时仍可临时调整。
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
        {(() => {
          const totalMatches = normalizedQuery
            ? CORE_FIELD_OPTIONS.filter(
                (o) =>
                  o.fieldLabel.toLowerCase().includes(normalizedQuery) ||
                  o.fieldKey.toLowerCase().includes(normalizedQuery)
              ).length
            : CORE_FIELD_OPTIONS.length;

          if (normalizedQuery && totalMatches === 0) {
            return (
              <div className="border-t border-border-strong/75 px-6 sm:px-8 py-8 text-center space-y-2">
                <p className="wb-meta text-[13px]">
                  未找到包含「<span className="text-ink-900 font-medium">{fieldQuery.trim()}</span>」的核心字段
                </p>
                <button
                  type="button"
                  onClick={() => setFieldQuery('')}
                  className="wb-btn-secondary h-8 px-3 text-[12px]"
                >
                  清空搜索
                </button>
              </div>
            );
          }

          return (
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
                      <p className="wb-meta text-[12.5px] text-ink-400">本组无匹配项</p>
                    ) : (
                      <div className="flex flex-wrap gap-2">
                        {filtered.map((option) => {
                          const on = focusFields.includes(option.fieldKey);
                          const isCoreSix = CORE_SIX_FIELD_KEYS.includes(option.fieldKey);
                          const isProtected = isProtectedFieldKey(option.fieldKey);
                          return (
                            <button
                              key={option.fieldKey}
                              type="button"
                              aria-pressed={on}
                              onClick={() => toggleField(option.fieldKey)}
                              className={`wb-field-chip inline-flex items-center gap-1.5 ${on ? 'is-selected' : ''}`}
                              title={`${option.fieldLabel} (${option.fieldKey})${isCoreSix ? ' · 核心 6 项' : ''}${isProtected ? ' · 受高风险硬护栏保护，不可豁免' : ''}`}
                            >
                              <span>{option.fieldLabel}</span>
                              {isCoreSix && (
                                <span className="text-[12px] opacity-70">核心</span>
                              )}
                              {!isCoreSix && isProtected && (
                                <span className="text-[12px] opacity-65">护栏</span>
                              )}
                            </button>
                          );
                        })}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          );
        })()}
      </section>
      )}

      {/* Section 2A: Dedicated Datasource Management Console (/settings/datasources) */}
      {effectiveShowDatasources && (
        <DatasourcesPanel
          scanPrefix={scanPrefix}
          oldSourceMode={oldSourceMode}
          oldScanPrefix={oldScanPrefix}
          onChangeScanPrefix={setScanPrefix}
          onChangeOldSourceMode={setOldSourceMode}
          onChangeOldScanPrefix={setOldScanPrefix}
        />
      )}

      {/* Section 2B: Dedicated Schedule Orchestration Console (/tasks/schedules) */}
      {effectiveShowSchedule && (
        <BatchSchedulesPanel
          scheduleEnabled={scheduleEnabled}
          scheduleTime={scheduleTime}
          scheduleIntervalMinutes={scheduleIntervalMinutes}
          onChangeScheduleEnabled={setScheduleEnabled}
          onChangeScheduleTime={setScheduleTime}
          onChangeScheduleIntervalMinutes={setScheduleIntervalMinutes}
          onGoToBatchJobs={onGoToBatchJobs}
          onNavigatePath={onNavigatePath}
        />
      )}

      {/* Section 3: Tolerance & Ignore Whitelist (Extracted dedicated component) */}
      {effectiveShowWhitelist && (
        <IgnoreRulesSection rules={ignoreRules} onReload={reloadRules} />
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
            <span className="wb-badge wb-num">
              推送邮箱 {(alerts.pushEmails || []).length} 个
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

              <div className="min-w-0 space-y-2 pt-1">
                <div className="flex flex-wrap items-baseline justify-between gap-2">
                  <span className="wb-meta text-ink-900 font-medium block">报告推送邮箱</span>
                  <span className="wb-meta text-[12px]">
                    配置后可在「推送对比报告」弹窗中直接勾选发送，无需重复输入。
                  </span>
                </div>
                <div className="flex items-center gap-2 min-w-0">
                  <input
                    type="email"
                    value={pushEmailDraft}
                    onChange={(event) => {
                      setPushEmailDraft(event.target.value);
                      if (pushEmailError) setPushEmailError(null);
                    }}
                    onKeyDown={(event) => {
                      if (event.key === 'Enter') {
                        event.preventDefault();
                        addPushEmail();
                      }
                    }}
                    placeholder="输入报告推送邮箱后按回车或点击添加，如 name@ruiinsurance.com"
                    className={`wb-input box-border min-w-0 flex-1 ${
                      pushEmailError ? 'wb-input-error' : ''
                    }`}
                  />
                  <button type="button" className="wb-btn-secondary shrink-0" onClick={addPushEmail}>
                    添加
                  </button>
                </div>
                {pushEmailError && (
                  <p role="alert" className="text-[12.5px] font-medium text-danger">
                    {pushEmailError}
                  </p>
                )}
                <div className="flex flex-wrap gap-1.5 pt-0.5">
                  {(alerts.pushEmails || []).length === 0 ? (
                    <p className="wb-meta">尚未配置报告推送邮箱，添加并保存后可在报告推送时直接选用。</p>
                  ) : (
                    (alerts.pushEmails || []).map((email) => (
                      <span
                        key={email}
                        className="wb-chip wb-chip-active wb-data pr-1.5 gap-1.5"
                      >
                        <span>{email}</span>
                        <button
                          type="button"
                          onClick={() => removePushEmail(email)}
                          aria-label={`移除推送邮箱 ${email}`}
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

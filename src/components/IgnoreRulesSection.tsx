import React, { useMemo, useState } from 'react';
import {
  AlertCircle,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Loader2,
  Pencil,
  Plus,
  Search,
  ShieldAlert,
  X,
} from 'lucide-react';
import type { IgnoreRule, IgnoreRuleType } from '../types/contract';
import { apiJson } from '../utils/api';
import {
  describeTolerance,
  HARD_GUARD_CATEGORIES,
  validateFieldRuleKey,
  validateRegionRuleInput,
} from '../utils/ignoreRules';
import { GlassRadioGroup } from './GlassRadioGroup';

export interface IgnoreRulesSectionProps {
  rules: IgnoreRule[];
  onReload: () => Promise<void>;
}

interface RegionPreset {
  id: string;
  label: string;
  page: string;
  x1: string;
  y1: string;
  x2: string;
  y2: string;
  tolerance: string;
  reason: string;
}

const REGION_PRESETS: RegionPreset[] = [
  {
    id: 'header',
    label: '顶部页眉区',
    page: '0',
    x1: '0.00',
    y1: '0.00',
    x2: '1.00',
    y2: '0.08',
    tolerance: '1.0',
    reason: '页眉动态编号或版式微调',
  },
  {
    id: 'footer',
    label: '底部页脚/页码',
    page: '0',
    x1: '0.00',
    y1: '0.92',
    x2: '1.00',
    y2: '1.00',
    tolerance: '1.0',
    reason: '页脚动态页码或打印批次标识',
  },
  {
    id: 'top_right',
    label: '右上角流水区',
    page: '1',
    x1: '0.65',
    y1: '0.00',
    x2: '1.00',
    y2: '0.12',
    tolerance: '1.0',
    reason: '右上角系统流水号/批次号区域',
  },
  {
    id: 'bottom_left',
    label: '左下角附注区',
    page: '0',
    x1: '0.00',
    y1: '0.85',
    x2: '0.45',
    y2: '1.00',
    tolerance: '0.20',
    reason: '左下角低风险附注/渲染微偏容差',
  },
];

const FIELD_EXAMPLE_CHIPS = [
  { key: 'PrintTime', label: 'PrintTime（打印时间标识）' },
  { key: 'WatermarkNote', label: 'WatermarkNote（水印说明）' },
  { key: '页眉流水编号', label: '页眉流水编号' },
  { key: '打印批次附注', label: '打印批次附注' },
];

function formatShortTime(iso: string | null | undefined): string {
  if (!iso) return '';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

export const IgnoreRulesSection: React.FC<IgnoreRulesSectionProps> = ({
  rules,
  onReload,
}) => {
  // Filter & search state
  const [searchQuery, setSearchQuery] = useState('');
  const [typeFilter, setTypeFilter] = useState<'all' | IgnoreRuleType>('all');
  const [statusFilter, setStatusFilter] = useState<'all' | 'enabled' | 'disabled'>('all');

  // Hard guard drawer
  const [guardDrawerOpen, setGuardDrawerOpen] = useState(false);

  // Add / Edit form state
  const [formOpen, setFormOpen] = useState(false);
  const [editingRuleId, setEditingRuleId] = useState<string | null>(null);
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

  // Action & local feedback state (decoupled from bottom sticky save bar)
  const [saving, setSaving] = useState(false);
  const [togglingId, setTogglingId] = useState<string | null>(null);
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);
  const [sectionError, setSectionError] = useState<string | null>(null);
  const [sectionNotice, setSectionNotice] = useState<string | null>(null);

  const enabledCount = useMemo(() => rules.filter((r) => r.enabled).length, [rules]);

  const filteredRules = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return rules.filter((r) => {
      if (typeFilter !== 'all' && r.ruleType !== typeFilter) return false;
      if (statusFilter === 'enabled' && !r.enabled) return false;
      if (statusFilter === 'disabled' && r.enabled) return false;
      if (!q) return true;
      const hay = [
        r.name,
        r.fieldKey,
        r.templatePrefix,
        r.reason,
        r.createdBy,
        r.id,
      ]
        .join(' ')
        .toLowerCase();
      return hay.includes(q);
    });
  }, [rules, searchQuery, typeFilter, statusFilter]);

  const fieldValidationError = useMemo(() => {
    if (!formOpen || ruleType !== 'field') return null;
    if (!ruleFieldKey.trim()) return null;
    return validateFieldRuleKey(ruleFieldKey);
  }, [formOpen, ruleType, ruleFieldKey]);

  const regionValidationError = useMemo(() => {
    if (!formOpen || ruleType !== 'region') return null;
    return validateRegionRuleInput({
      page: rulePage,
      x1: ruleX1,
      y1: ruleY1,
      x2: ruleX2,
      y2: ruleY2,
      tolerance: ruleTol,
    });
  }, [formOpen, ruleType, rulePage, ruleX1, ruleY1, ruleX2, ruleY2, ruleTol]);

  const formValidationError =
    ruleType === 'field' ? fieldValidationError : regionValidationError;

  const canSubmit = useMemo(() => {
    if (saving) return false;
    if (ruleType === 'field') {
      return Boolean(ruleFieldKey.trim()) && !fieldValidationError;
    }
    return !regionValidationError;
  }, [saving, ruleType, ruleFieldKey, fieldValidationError, regionValidationError]);

  const resetForm = () => {
    setEditingRuleId(null);
    setRuleType('field');
    setRuleName('');
    setRulePrefix('');
    setRuleFieldKey('');
    setRulePage('1');
    setRuleX1('0.05');
    setRuleY1('0.05');
    setRuleX2('0.95');
    setRuleY2('0.18');
    setRuleTol('1.0');
    setRuleReason('');
  };

  const openCreateForm = () => {
    if (formOpen && !editingRuleId) {
      setFormOpen(false);
      return;
    }
    resetForm();
    setSectionError(null);
    setSectionNotice(null);
    setFormOpen(true);
  };

  const openEditForm = (rule: IgnoreRule) => {
    setEditingRuleId(rule.id);
    setRuleType(rule.ruleType);
    setRuleName(rule.name || '');
    setRulePrefix(rule.templatePrefix || '');
    setRuleFieldKey(rule.fieldKey || '');
    setRulePage(rule.page != null && rule.page > 0 ? String(rule.page) : '0');
    setRuleX1(rule.x1 != null ? String(rule.x1) : '0.05');
    setRuleY1(rule.y1 != null ? String(rule.y1) : '0.05');
    setRuleX2(rule.x2 != null ? String(rule.x2) : '0.95');
    setRuleY2(rule.y2 != null ? String(rule.y2) : '0.18');
    setRuleTol(typeof rule.tolerance === 'number' ? String(rule.tolerance) : '1.0');
    setRuleReason(rule.reason || '');
    setSectionError(null);
    setSectionNotice(null);
    setFormOpen(true);
  };

  const applyRegionPreset = (preset: RegionPreset) => {
    setRulePage(preset.page);
    setRuleX1(preset.x1);
    setRuleY1(preset.y1);
    setRuleX2(preset.x2);
    setRuleY2(preset.y2);
    setRuleTol(preset.tolerance);
    if (!ruleName.trim()) setRuleName(preset.label);
    if (!ruleReason.trim()) setRuleReason(preset.reason);
  };

  const handleSubmitRule = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!canSubmit) return;
    setSaving(true);
    setSectionError(null);
    setSectionNotice(null);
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
              name: ruleName.trim() || `区域豁免 · P.${rulePage === '0' || !rulePage.trim() ? 'ALL' : rulePage}`,
              templatePrefix: rulePrefix.trim(),
              page: rulePage.trim() && Number(rulePage) > 0 ? Number(rulePage) : null,
              x1: Number(ruleX1),
              y1: Number(ruleY1),
              x2: Number(ruleX2),
              y2: Number(ruleY2),
              tolerance: Number(ruleTol),
              reason: ruleReason.trim() || '坐标区域容差豁免',
            };

      const isEdit = Boolean(editingRuleId);
      const endpoint = isEdit
        ? `/api/v1/ignore-rules/${encodeURIComponent(editingRuleId!)}`
        : '/api/v1/ignore-rules';
      const { response, data } = await apiJson<{ error?: { message?: string } }>(endpoint, {
        method: isEdit ? 'PATCH' : 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      if (!response.ok) {
        throw new Error(data?.error?.message || (isEdit ? '更新白名单规则失败' : '新增白名单规则失败'));
      }
      await onReload();
      setFormOpen(false);
      resetForm();
      setSectionNotice(isEdit ? '白名单规则已更新并即时生效。' : '已新增白名单规则并即时生效。');
    } catch (err) {
      setSectionError(err instanceof Error ? err.message : '保存白名单规则失败');
    } finally {
      setSaving(false);
    }
  };

  const handleToggleRule = async (rule: IgnoreRule) => {
    setTogglingId(rule.id);
    setSectionError(null);
    setSectionNotice(null);
    try {
      const { response, data } = await apiJson<{ error?: { message?: string } }>(
        `/api/v1/ignore-rules/${encodeURIComponent(rule.id)}`,
        {
          method: 'PATCH',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ enabled: !rule.enabled }),
        }
      );
      if (!response.ok) {
        throw new Error(data?.error?.message || '切换规则状态失败');
      }
      await onReload();
      setSectionNotice(`已${!rule.enabled ? '启用' : '停用'}规则「${rule.name}」。`);
    } catch (err) {
      setSectionError(err instanceof Error ? err.message : '切换规则状态失败');
    } finally {
      setTogglingId(null);
    }
  };

  const handleDeleteRule = async (rule: IgnoreRule) => {
    setSectionError(null);
    setSectionNotice(null);
    try {
      const { response, data } = await apiJson<{ error?: { message?: string } }>(
        `/api/v1/ignore-rules/${encodeURIComponent(rule.id)}`,
        { method: 'DELETE' }
      );
      if (!response.ok) {
        throw new Error(data?.error?.message || '删除白名单规则失败');
      }
      setConfirmDeleteId(null);
      if (editingRuleId === rule.id) {
        setFormOpen(false);
        resetForm();
      }
      await onReload();
      setSectionNotice(`已删除白名单规则「${rule.name}」。`);
    } catch (err) {
      setSectionError(err instanceof Error ? err.message : '删除白名单规则失败');
    }
  };

  // Preview coordinates for A4 thumbnail
  const previewCoords = useMemo(() => {
    const x1 = Number(ruleX1);
    const y1 = Number(ruleY1);
    const x2 = Number(ruleX2);
    const y2 = Number(ruleY2);
    const valid =
      [x1, y1, x2, y2].every((v) => Number.isFinite(v) && v >= 0 && v <= 1) &&
      x1 < x2 &&
      y1 < y2;
    return { x1, y1, x2, y2, valid };
  }, [ruleX1, ruleY1, ruleX2, ruleY2]);

  const tolNum = Number.isFinite(Number(ruleTol)) ? Math.max(0, Math.min(1, Number(ruleTol))) : 1;

  return (
    <section
      id="settings-whitelist"
      className="glass-panel rounded-none wb-sheet-pad space-y-5 scroll-mt-32"
      aria-label="容差与忽略白名单"
    >
      {/* Header Row */}
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="space-y-1.5 min-w-0">
          <div className="flex flex-wrap items-center gap-2.5">
            <h3 className="wb-subtitle">容差与忽略白名单</h3>
            <span className="wb-badge wb-badge-brand wb-num">
              {enabledCount} / {rules.length} 条启用
            </span>
            <span className="wb-badge">变更即时生效</span>
          </div>
          <p className="wb-meta">
            作用于 PDF 单份核验、验收台账与批量跑批：命中的低风险差异将降级标为「已豁免」且保留审计追溯；高风险差异受 Fail-Closed 硬护栏保护不可豁免。
          </p>
        </div>
        <div className="flex items-center gap-2 flex-wrap shrink-0">
          <button
            type="button"
            onClick={() => setGuardDrawerOpen((v) => !v)}
            aria-expanded={guardDrawerOpen}
            className="wb-btn-secondary h-9 px-3 text-[12.5px] inline-flex items-center gap-1.5"
          >
            <ShieldAlert className="w-3.5 h-3.5 text-brand-600" />
            <span>不可豁免红线 (11)</span>
            {guardDrawerOpen ? (
              <ChevronUp className="w-3.5 h-3.5" />
            ) : (
              <ChevronDown className="w-3.5 h-3.5" />
            )}
          </button>
          <button
            type="button"
            onClick={openCreateForm}
            aria-expanded={formOpen && !editingRuleId}
            className={formOpen && !editingRuleId ? 'wb-btn-secondary' : 'wb-btn-primary'}
          >
            {formOpen && !editingRuleId ? (
              <X className="w-3.5 h-3.5" />
            ) : (
              <Plus className="w-3.5 h-3.5" />
            )}
            <span>{formOpen && !editingRuleId ? '收起表单' : '新增白名单规则'}</span>
          </button>
        </div>
      </div>

      {/* Collapsible 11-Category Fail-Closed Hard Guard Drawer */}
      {guardDrawerOpen && (
        <div className="border border-border-strong/75 bg-surface-0">
          <div className="px-4 py-2.5 border-b border-border-subtle bg-surface-1 flex items-center justify-between gap-2">
            <span className="text-[12.5px] font-semibold text-ink-900">
              Fail-Closed 高风险硬护栏（以下 11 类差异即便配置白名单也强制禁止豁免）
            </span>
            <button
              type="button"
              onClick={() => setGuardDrawerOpen(false)}
              className="text-[12px] text-ink-500 hover:text-ink-900"
            >
              收起
            </button>
          </div>
          <div className="wb-hairline-grid grid-cols-1 md:grid-cols-2">
            {HARD_GUARD_CATEGORIES.map((cat, idx) => (
              <div key={cat.id} className="wb-hairline-cell px-4 py-2.5 bg-surface-0">
                <div className="text-[12.5px] font-medium text-ink-900">
                  <span className="wb-mono text-ink-400 mr-1.5">{String(idx + 1).padStart(2, '0')}</span>
                  {cat.label}
                </div>
                <div className="text-[12px] text-ink-600 mt-0.5">{cat.detail}</div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* In-Section Feedback Banner (Decoupled from bottom sticky save bar) */}
      {sectionError && (
        <div
          role="alert"
          className="px-3.5 py-2.5 bg-danger-soft/75 border border-danger-line text-danger text-[13px] flex items-center justify-between gap-2"
        >
          <div className="flex items-center gap-2 min-w-0">
            <AlertCircle className="w-4 h-4 shrink-0" />
            <span>{sectionError}</span>
          </div>
          <button
            type="button"
            onClick={() => setSectionError(null)}
            className="text-[12px] text-danger hover:underline shrink-0"
          >
            关闭
          </button>
        </div>
      )}
      {sectionNotice && !sectionError && (
        <div
          role="status"
          className="px-3.5 py-2 bg-surface-1 border border-border-strong/75 text-success text-[12.5px] font-medium flex items-center justify-between gap-2"
        >
          <div className="flex items-center gap-2 min-w-0">
            <CheckCircle2 className="w-4 h-4 shrink-0" />
            <span>{sectionNotice}</span>
          </div>
          <button
            type="button"
            onClick={() => setSectionNotice(null)}
            className="text-[12px] text-ink-500 hover:text-ink-900 shrink-0"
          >
            关闭
          </button>
        </div>
      )}

      {/* Unified Add / Edit Rule Form */}
      {formOpen && (
        <form
          onSubmit={handleSubmitRule}
          className="wb-glass-well p-4 sm:p-5 space-y-4 text-[13.5px]"
        >
          <div className="flex flex-wrap items-center justify-between gap-2 pb-2.5 border-b border-border-subtle">
            <span className="wb-card-title text-[14px] text-ink-900">
              {editingRuleId ? `编辑白名单规则 (${editingRuleId})` : '新增白名单规则'}
            </span>
            <button
              type="button"
              onClick={() => {
                setFormOpen(false);
                resetForm();
              }}
              className="text-[12px] text-ink-500 hover:text-ink-900 inline-flex items-center gap-1"
            >
              <X className="w-3.5 h-3.5" />
              <span>关闭</span>
            </button>
          </div>

          <div className="flex flex-wrap items-center gap-3">
            {editingRuleId ? (
              <span className="wb-badge wb-badge-brand">
                {ruleType === 'field' ? '字段级忽略（类型不可更改）' : '坐标区域容差（类型不可更改）'}
              </span>
            ) : (
              <GlassRadioGroup
                ariaLabel="忽略规则类型"
                value={ruleType}
                onChange={(val) => setRuleType(val)}
                options={[
                  { value: 'field', label: '字段级忽略' },
                  { value: 'region', label: '坐标区域容差' },
                ]}
              />
            )}
            <input
              type="text"
              value={ruleName}
              onChange={(e) => setRuleName(e.target.value)}
              placeholder="规则名称（可选，留空自动生成）"
              className="wb-input flex-1 min-w-[170px]"
            />
            <input
              type="text"
              value={rulePrefix}
              onChange={(e) => setRulePrefix(e.target.value)}
              placeholder="模板/险种/保单前缀（留空=全局）"
              className="wb-input flex-1 min-w-[190px]"
            />
          </div>

          {ruleType === 'field' ? (
            <div className="space-y-3">
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                <input
                  type="text"
                  required
                  value={ruleFieldKey}
                  onChange={(e) => setRuleFieldKey(e.target.value)}
                  placeholder="字段标识或 ≥4 字符关键字（如 PrintTime、页眉流水编号）"
                  className="wb-input"
                />
                <input
                  type="text"
                  value={ruleReason}
                  onChange={(e) => setRuleReason(e.target.value)}
                  placeholder="豁免理由说明（写入审计日志）"
                  className="wb-input"
                />
              </div>
              <div className="flex flex-wrap items-center gap-1.5">
                <span className="text-[12px] text-ink-500">常见低噪示例：</span>
                {FIELD_EXAMPLE_CHIPS.map((chip) => (
                  <button
                    key={chip.key}
                    type="button"
                    onClick={() => setRuleFieldKey(chip.key)}
                    className="wb-btn-secondary h-7 px-2.5 text-[12px]"
                  >
                    {chip.label}
                  </button>
                ))}
              </div>
            </div>
          ) : (
            <div className="grid grid-cols-1 lg:grid-cols-[minmax(0,1fr)_180px] gap-4 items-start">
              <div className="space-y-3">
                {/* Quick Region Presets */}
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="text-[12px] text-ink-500">常用区域预设：</span>
                  {REGION_PRESETS.map((preset) => (
                    <button
                      key={preset.id}
                      type="button"
                      onClick={() => applyRegionPreset(preset)}
                      className="wb-btn-secondary h-7 px-2.5 text-[12px]"
                    >
                      {preset.label}
                    </button>
                  ))}
                </div>

                {/* Coordinates Row */}
                <div className="grid grid-cols-2 sm:grid-cols-5 gap-2">
                  <label className="space-y-1">
                    <span className="text-[12px] text-ink-500 block">页码 (0=全页)</span>
                    <input
                      type="number"
                      min={0}
                      max={9999}
                      value={rulePage}
                      onChange={(e) => setRulePage(e.target.value)}
                      className="wb-input wb-num w-full h-9 px-2.5"
                    />
                  </label>
                  <label className="space-y-1">
                    <span className="text-[12px] text-ink-500 block">左 x1 (0–1)</span>
                    <input
                      type="number"
                      step="0.01"
                      min={0}
                      max={1}
                      value={ruleX1}
                      onChange={(e) => setRuleX1(e.target.value)}
                      className="wb-input wb-num w-full h-9 px-2.5"
                    />
                  </label>
                  <label className="space-y-1">
                    <span className="text-[12px] text-ink-500 block">上 y1 (0–1)</span>
                    <input
                      type="number"
                      step="0.01"
                      min={0}
                      max={1}
                      value={ruleY1}
                      onChange={(e) => setRuleY1(e.target.value)}
                      className="wb-input wb-num w-full h-9 px-2.5"
                    />
                  </label>
                  <label className="space-y-1">
                    <span className="text-[12px] text-ink-500 block">右 x2 (0–1)</span>
                    <input
                      type="number"
                      step="0.01"
                      min={0}
                      max={1}
                      value={ruleX2}
                      onChange={(e) => setRuleX2(e.target.value)}
                      className="wb-input wb-num w-full h-9 px-2.5"
                    />
                  </label>
                  <label className="space-y-1">
                    <span className="text-[12px] text-ink-500 block">下 y2 (0–1)</span>
                    <input
                      type="number"
                      step="0.01"
                      min={0}
                      max={1}
                      value={ruleY2}
                      onChange={(e) => setRuleY2(e.target.value)}
                      className="wb-input wb-num w-full h-9 px-2.5"
                    />
                  </label>
                </div>

                {/* Tolerance Slider + Numeric + Semantic Explanation */}
                <div className="flex flex-wrap items-center gap-3 px-3 py-2.5 bg-surface-0 border border-border-subtle">
                  <span className="text-[12.5px] font-medium text-ink-800">视觉容差阈值</span>
                  <input
                    type="range"
                    min={0}
                    max={1}
                    step={0.05}
                    value={tolNum}
                    onChange={(e) => setRuleTol(e.target.value)}
                    aria-label="视觉容差滑块"
                    className="w-32 accent-[#2563eb]"
                  />
                  <input
                    type="number"
                    step="0.05"
                    min={0}
                    max={1}
                    value={ruleTol}
                    onChange={(e) => setRuleTol(e.target.value)}
                    aria-label="视觉容差数值"
                    className="wb-input wb-num h-8 w-20 px-2 text-[12.5px]"
                  />
                  <span className="text-[12px] text-ink-600">{describeTolerance(tolNum)}</span>
                </div>

                <input
                  type="text"
                  value={ruleReason}
                  onChange={(e) => setRuleReason(e.target.value)}
                  placeholder="区域豁免理由（如：电子回执页脚动态批次号区域）"
                  className="wb-input w-full"
                />
              </div>

              {/* Live 2D A4 Page Region Preview */}
              <div className="flex flex-col items-center gap-1.5">
                <div className="text-[12px] text-ink-500">
                  A4 区域示意（{rulePage === '0' || !rulePage.trim() ? '全页' : `第 ${rulePage} 页`}）
                </div>
                <div
                  className="relative w-[132px] h-[186px] bg-surface-0 border border-border-strong overflow-hidden"
                  aria-label="坐标区域示意预览"
                >
                  {/* Subtle synthetic document lines for spatial context */}
                  <div className="absolute inset-x-3 top-3 h-1 bg-surface-2" />
                  <div className="absolute inset-x-3 top-7 h-1 bg-surface-2 w-2/3" />
                  <div className="absolute inset-x-3 top-14 h-px bg-border-subtle" />
                  <div className="absolute inset-x-3 top-20 h-1 bg-surface-2" />
                  <div className="absolute inset-x-3 top-24 h-1 bg-surface-2 w-4/5" />
                  <div className="absolute inset-x-3 bottom-4 h-1 bg-surface-2 w-1/2" />

                  {previewCoords.valid ? (
                    <div
                      className="absolute border-2 border-brand-600 bg-brand-600/15 transition-all"
                      style={{
                        left: `${previewCoords.x1 * 100}%`,
                        top: `${previewCoords.y1 * 100}%`,
                        width: `${(previewCoords.x2 - previewCoords.x1) * 100}%`,
                        height: `${(previewCoords.y2 - previewCoords.y1) * 100}%`,
                      }}
                    />
                  ) : (
                    <div className="absolute inset-0 bg-danger-soft/60 flex items-center justify-center p-2 text-center text-[12px] text-danger font-medium">
                      坐标无效
                    </div>
                  )}
                </div>
                <div className="wb-mono wb-num text-[12px] text-ink-500">
                  {previewCoords.valid
                    ? `(${previewCoords.x1.toFixed(2)},${previewCoords.y1.toFixed(2)})~(${previewCoords.x2.toFixed(2)},${previewCoords.y2.toFixed(2)})`
                    : '需 x1<x2 且 y1<y2'}
                </div>
              </div>
            </div>
          )}

          {formValidationError && (
            <div
              role="alert"
              className="px-3 py-2 bg-danger-soft/75 border border-danger-line text-danger text-[12.5px] flex items-center gap-2"
            >
              <AlertCircle className="w-4 h-4 shrink-0" />
              <span>{formValidationError}</span>
            </div>
          )}

          <div className="flex justify-end gap-2 pt-1">
            <button
              type="button"
              onClick={() => {
                setFormOpen(false);
                resetForm();
              }}
              className="wb-btn-ghost"
            >
              取消
            </button>
            <button
              type="submit"
              disabled={!canSubmit}
              className="wb-btn-primary"
            >
              {saving ? (
                <Loader2 className="w-3.5 h-3.5 animate-spin" />
              ) : editingRuleId ? (
                <Pencil className="w-3.5 h-3.5" />
              ) : (
                <Plus className="w-3.5 h-3.5" />
              )}
              <span>{editingRuleId ? '保存规则修改' : '确认新增规则'}</span>
            </button>
          </div>
        </form>
      )}

      {/* Search & Filter Toolbar (shown when rules exist) */}
      {rules.length > 0 && (
        <div className="flex flex-wrap items-center justify-between gap-2.5 pt-1">
          <div className="relative flex-1 min-w-[200px] max-w-[320px]">
            <Search className="w-3.5 h-3.5 text-ink-400 absolute left-2.5 top-1/2 -translate-y-1/2 pointer-events-none" />
            <input
              type="text"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="搜索规则名、关键字、前缀或理由"
              aria-label="搜索白名单规则"
              className="wb-input h-9 w-full pl-8 pr-3 text-[12.5px]"
            />
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <GlassRadioGroup
              ariaLabel="按规则类型筛选"
              value={typeFilter}
              onChange={(v) => setTypeFilter(v as 'all' | IgnoreRuleType)}
              options={[
                { value: 'all', label: '全部类型' },
                { value: 'field', label: '字段级' },
                { value: 'region', label: '坐标区域' },
              ]}
            />
            <GlassRadioGroup
              ariaLabel="按启用状态筛选"
              value={statusFilter}
              onChange={(v) => setStatusFilter(v as 'all' | 'enabled' | 'disabled')}
              options={[
                { value: 'all', label: '全部状态' },
                { value: 'enabled', label: '已启用' },
                { value: 'disabled', label: '已停用' },
              ]}
            />
          </div>
        </div>
      )}

      {/* Rule List */}
      {rules.length === 0 ? (
        <div className="wb-glass-well px-5 py-8 text-center space-y-1.5">
          <p className="wb-meta font-medium text-ink-800">暂无容差或忽略白名单规则</p>
          <p className="wb-meta text-[13px]">
            点击右上角「新增白名单规则」配置，或在 PDF 对比验证与验收台账中一键加入豁免。
          </p>
        </div>
      ) : filteredRules.length === 0 ? (
        <div className="wb-glass-well px-5 py-6 text-center space-y-2">
          <p className="wb-meta text-[13px]">当前筛选条件下没有匹配的白名单规则</p>
          <button
            type="button"
            onClick={() => {
              setSearchQuery('');
              setTypeFilter('all');
              setStatusFilter('all');
            }}
            className="wb-btn-secondary h-8 px-3 text-[12px]"
          >
            重置筛选条件
          </button>
        </div>
      ) : (
        <div className="border border-border-strong/75 divide-y divide-border-subtle max-h-[420px] overflow-y-auto">
          {filteredRules.map((rule) => {
            const confirming = confirmDeleteId === rule.id;
            const isToggling = togglingId === rule.id;
            const updatedLabel = formatShortTime(rule.updatedAt || rule.createdAt);
            return (
              <div
                key={rule.id}
                className={`px-4 py-3 flex flex-wrap items-center justify-between gap-3 transition-colors ${
                  rule.enabled
                    ? 'bg-surface-0/26 hover:bg-surface-0/45'
                    : 'bg-surface-1/60 opacity-80 hover:opacity-100'
                }`}
              >
                <div className="min-w-0 flex-1 space-y-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="wb-badge wb-badge-brand">
                      {rule.ruleType === 'field' ? '字段' : '区域'}
                    </span>
                    <span className="wb-card-title text-[14px] text-ink-900">{rule.name}</span>
                    {rule.templatePrefix ? (
                      <span className="wb-badge wb-num">前缀：{rule.templatePrefix}</span>
                    ) : (
                      <span className="wb-badge">全局生效</span>
                    )}
                    <span className="wb-mono text-[12.5px] text-ink-700">
                      {rule.ruleType === 'field'
                        ? `关键字：${rule.fieldKey}`
                        : `P.${rule.page || '全'} (${rule.x1?.toFixed(2)},${rule.y1?.toFixed(2)})~(${rule.x2?.toFixed(2)},${rule.y2?.toFixed(2)}) · 容差 ${rule.tolerance}`}
                    </span>
                  </div>
                  <div className="flex flex-wrap items-center gap-x-3 gap-y-0.5 text-[12.5px] text-ink-500">
                    {rule.reason && <span className="truncate max-w-[460px]">{rule.reason}</span>}
                    <span className="wb-mono text-[12px] text-ink-400">
                      {rule.createdBy || '质检复核员'}
                      {updatedLabel ? ` · ${updatedLabel}` : ''}
                    </span>
                  </div>
                </div>

                <div className="flex items-center gap-2 shrink-0">
                  <button
                    type="button"
                    role="switch"
                    aria-checked={rule.enabled}
                    disabled={isToggling}
                    onClick={() => void handleToggleRule(rule)}
                    className={`wb-switch ${rule.enabled ? 'is-on' : ''}`}
                  >
                    <span className="wb-switch-knob" aria-hidden="true" />
                    <span>{rule.enabled ? '已启用' : '已停用'}</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => openEditForm(rule)}
                    className="wb-btn-secondary h-8 px-2.5 text-[12px] inline-flex items-center gap-1"
                    title="编辑规则"
                  >
                    <Pencil className="w-3 h-3" />
                    <span>编辑</span>
                  </button>
                  {confirming ? (
                    <div className="inline-flex items-center gap-1.5">
                      <button
                        type="button"
                        onClick={() => void handleDeleteRule(rule)}
                        className="wb-btn-danger h-8 px-2.5 text-[12px]"
                      >
                        确认删除?
                      </button>
                      <button
                        type="button"
                        onClick={() => setConfirmDeleteId(null)}
                        className="wb-btn-ghost h-8 px-2 text-[12px]"
                      >
                        取消
                      </button>
                    </div>
                  ) : (
                    <button
                      type="button"
                      onClick={() => setConfirmDeleteId(rule.id)}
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
  );
};

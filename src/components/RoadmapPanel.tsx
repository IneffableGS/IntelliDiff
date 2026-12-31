import React, { useEffect, useMemo, useState } from 'react';
import { RoadmapCategory, RoadmapEntry } from '../types/roadmap';
import { ROADMAP_SEED_ENTRIES } from '../data/roadmapSeed';
import { ROADMAP_SEED_20261219 } from '../data/roadmapSeed20261219';
import { ROADMAP_SEED_20261220 } from '../data/roadmapSeed20261220';
import { ROADMAP_SEED_20261221 } from '../data/roadmapSeed20261221';
import { ROADMAP_SEED_20261222 } from '../data/roadmapSeed20261222';
import { ROADMAP_SEED_20261223 } from '../data/roadmapSeed20261223';
import { ROADMAP_SEED_20261224 } from '../data/roadmapSeed20261224';
import { ROADMAP_SEED_20261225 } from '../data/roadmapSeed20261225';
import { ROADMAP_SEED_20261226 } from '../data/roadmapSeed20261226';
import { ROADMAP_SEED_20261231 } from '../data/roadmapSeed20261231';

const ALL_ROADMAP_SEED_ENTRIES: RoadmapEntry[] = [
  ...ROADMAP_SEED_20261231,
  ...ROADMAP_SEED_20261226,
  ...ROADMAP_SEED_20261225,
  ...ROADMAP_SEED_20261224,
  ...ROADMAP_SEED_20261223,
  ...ROADMAP_SEED_20261222,
  ...ROADMAP_SEED_20261221,
  ...ROADMAP_SEED_20261220,
  ...ROADMAP_SEED_20261219,
  ...ROADMAP_SEED_ENTRIES,
];
import { apiJson } from '../utils/api';
import {
  RoadmapCategoryBranch,
  RoadmapDateTreeNode,
  RoadmapDeliveredItem,
  RoadmapFileTree,
} from './RoadmapFileTree';
import { GlassRadioGroup } from './GlassRadioGroup';

const LOCAL_STORAGE_KEY = 'wb.roadmap.entries.v1';

const CATEGORY_ORDER: RoadmapCategory[] = [
  'feature',
  'ui',
  'engine',
  'infra',
  'fix',
];

const WEEKDAYS_ZH = ['周日', '周一', '周二', '周三', '周四', '周五', '周六'];

/**
 * Normalizes historical seed/API descriptions into clean, human-readable prose
 * free of code identifiers, table/file names, or route/file paths.
 */
const READABLE_TEXT_REPLACEMENTS: Array<[RegExp, string]> = [
  [/（\/roadmap）/g, ''],
  [/新增 roadmap_entries 数据表与 \/api\/v1\/roadmap-entries CRUD 接口及操作审计留痕/g, '新增路线图数据持久化存储、后端接口及操作审计留痕'],
  [/默认入口收敛至 \/login 会话门禁/g, '默认入口收敛至登录会话门禁'],
  [/未登录访问业务路径自动重定向至 \/login，接口返回 401 时清除会话并回退登录页/g, '未登录访问业务页面自动跳转至登录页，会话失效时自动清除状态并回退登录页'],
  [/登录页重构为 RUI_wallpaper 全屏壁纸 \+ 居中 25% 通透玻璃卡，支持统一认证与(?:工号|账号)密码/g, '登录页重构为瑞众主题全屏壁纸与居中通透界面，支持统一认证与账号密码登录'],
  [/工作台路由切换为 \/、\/contracts、\/verification-records、\/analytics、\/batch-jobs 等资源路径/g, '工作台各业务页面统一切换为语义化地址结构'],
  [/新增 \/analytics「验收看板」视图/g, '新增「验收看板」视图'],
  [/新增 GET \/api\/v1\/analytics\/overview，/g, '新增验收总览统计服务，'],
  [/新增 ignore_rules 字段与归一化坐标区域白名单/g, '新增字段级与坐标区域容差白名单'],
  [/自动裁剪固化缺陷局部截图至 \.data\/evidence，/g, '自动裁剪固化缺陷局部截图，'],
  [/新增 audit_logs 审计表与 AuditLogsModal 查看器/g, '新增操作审计日志存储与查看窗口'],
  [/并对 local_ocr_preview 展示/g, '并对本地 OCR 预览记录展示'],
  [/引入 OperatorIdentityBar 维护复核人姓名\/(?:工号|账号)并随 X-Operator-Name 请求头上报/g, '新增复核人身份栏，维护复核人姓名与账号并在操作留痕中自动上报'],
  [/workbench_settings 扩展 alerts_json 配置/g, '工作台设置扩展邮件告警配置'],
  [/StudioAnalytics 零依赖 SVG 趋势图表组件/g, '轻量化趋势图表组件'],
  [/新增 batch_job_events 与 batch_job_findings 表/g, '新增批量执行事件与字段差异留痕'],
  [/保留为 SKIPPED 待补齐态/g, '保留为待补齐状态'],
  [/将遗留 RUNNING 任务置为 INTERRUPTED/g, '将遗留运行中任务自动标记为中断状态'],
  [/实现 graphics\.py 矢量绘图与图片几何特征提取和差异比对/g, '实现矢量绘图与嵌入图片几何特征提取和差异比对'],
  [/实现 visual\.py 渲染配准、SSIM 前后指标计算与差异热力图接口/g, '实现双版页面渲染配准、相似度指标计算与视觉差异热力图'],
  [/实现 ocr_qr\.py 无矢量文字页 OCR 补充与二维码内容解码/g, '实现无矢量文字页 OCR 补充识别与二维码内容解码'],
  [/建立 batch_jobs \/ batch_job_items 任务表与 incoming\/processing\/done\/failed 对象生命周期/g, '建立批量任务与明细持久化模型及待处理、处理中、完成与失败全生命周期流转'],
  [/支持通过 DATABASE_URL 切换生产 MySQL（PyMySQL）持久化/g, '支持通过环境配置平滑切换生产级 MySQL 持久化存储'],
  [/完成 FastAPI \+ React\/Vite 全栈骨架、Alembic 初始迁移（验证记录与认证会话表）/g, '完成前后端全栈基础框架、核心数据表初始化'],
  [/创建 verification_records、users、sessions 初始数据库表结构与迁移脚本/g, '完成验证记录、用户与登录会话初始数据结构建设'],
  // Generic fallback stripping backticks, file paths, and source filenames
  [/`([^`]+)`/g, '$1'],
  [/\b(?:src|backend|docs|public|deploy)\/[^\s，。、；）)]+/g, ''],
  [/\/api\/v\d+\/[^\s，。、；）)]+/g, ''],
  [/\b[\w-]+\.(?:tsx?|jsx?|py|css|json|sql|md|yml|yaml|ini)\b/g, ''],
];

function formatReadableText(raw: string): string {
  let text = raw.trim();
  for (const [pattern, replacement] of READABLE_TEXT_REPLACEMENTS) {
    text = text.replace(pattern, replacement);
  }
  return text.replace(/\s{2,}/g, ' ').replace(/^[，。、；:\s]+/, '').trim();
}

function todayIsoDate(): string {
  const now = new Date();
  const y = now.getFullYear();
  const m = String(now.getMonth() + 1).padStart(2, '0');
  const d = String(now.getDate()).padStart(2, '0');
  return `${y}-${m}-${d}`;
}

function getWeekdayLabel(isoDate: string): string {
  const parts = isoDate.split('-').map(Number);
  if (parts.length !== 3 || parts.some((n) => Number.isNaN(n))) return '';
  const dt = new Date(parts[0], parts[1] - 1, parts[2]);
  return WEEKDAYS_ZH[dt.getDay()] || '';
}

function categoryLabel(cat: RoadmapCategory): string {
  switch (cat) {
    case 'feature':
      return '功能迭代';
    case 'ui':
      return '界面与交互';
    case 'engine':
      return '比对引擎';
    case 'infra':
      return '架构调整';
    case 'fix':
      return 'Bug 修复';
  }
}

function loadLocalEntries(): RoadmapEntry[] {
  try {
    const raw = localStorage.getItem(LOCAL_STORAGE_KEY);
    if (raw) {
      const parsed = JSON.parse(raw) as RoadmapEntry[];
      if (Array.isArray(parsed)) return parsed;
    }
  } catch {
    // ignore storage errors
  }
  return ALL_ROADMAP_SEED_ENTRIES;
}

const SUPERSEDED_SEED_IDS = new Set<string>(['RM-20261207-02']);

function mergeWithSeedEntries(items: RoadmapEntry[]): RoadmapEntry[] {
  const byId = new Map<string, RoadmapEntry>();
  for (const item of items) {
    if (SUPERSEDED_SEED_IDS.has(item.id)) continue;
    byId.set(item.id, item);
  }
  for (const seed of ALL_ROADMAP_SEED_ENTRIES) {
    if (!byId.has(seed.id)) {
      byId.set(seed.id, seed);
    }
  }
  return Array.from(byId.values());
}

interface RoadmapPanelProps {
  defaultAuthor?: string;
}

export const RoadmapPanel: React.FC<RoadmapPanelProps> = () => {
  const [entries, setEntries] = useState<RoadmapEntry[]>([]);
  const [loading, setLoading] = useState<boolean>(true);
  const [viewMode, setViewMode] = useState<'delivered' | 'reminders'>('delivered');

  useEffect(() => {
    let active = true;
    const load = async () => {
      setLoading(true);
      try {
        const { response, data } = await apiJson<{
          data?: { items?: RoadmapEntry[] };
        }>('/api/v1/roadmap-entries');
        if (!response.ok || !Array.isArray(data?.data?.items)) {
          throw new Error('fallback');
        }
        if (active) {
          setEntries(mergeWithSeedEntries(data.data.items));
        }
      } catch {
        if (active) {
          setEntries(mergeWithSeedEntries(loadLocalEntries()));
        }
      } finally {
        if (active) {
          setLoading(false);
        }
      }
    };
    void load();
    return () => {
      active = false;
    };
  }, []);

  const deliveredEntries = useMemo(() => {
    return entries
      .filter((item) => item.status === 'done')
      .sort((a, b) => {
        const dateCmp = b.entryDate.localeCompare(a.entryDate);
        if (dateCmp !== 0) return dateCmp;
        return (b.createdAt || b.id).localeCompare(a.createdAt || a.id);
      });
  }, [entries]);

  const reminderEntries = useMemo(() => {
    return entries
      .filter((item) => item.status === 'planned' || item.status === 'in_progress')
      .sort((a, b) => {
        const dateCmp = b.entryDate.localeCompare(a.entryDate);
        if (dateCmp !== 0) return dateCmp;
        return (b.createdAt || b.id).localeCompare(a.createdAt || a.id);
      });
  }, [entries]);

  const activeEntries = viewMode === 'delivered' ? deliveredEntries : reminderEntries;

  const dateTreeNodes = useMemo<RoadmapDateTreeNode[]>(() => {
    const dateMap = new Map<string, RoadmapEntry[]>();
    for (const item of activeEntries) {
      const list = dateMap.get(item.entryDate) || [];
      list.push(item);
      dateMap.set(item.entryDate, list);
    }

    return Array.from(dateMap.entries())
      .filter(([, dayEntries]) => dayEntries.length > 0)
      .sort(([a], [b]) => b.localeCompare(a))
      .map(([date, dayEntries]) => {
      const catMap = new Map<RoadmapCategory, RoadmapDeliveredItem[]>();
      for (const entry of dayEntries) {
        const list = catMap.get(entry.category) || [];
        list.push({
          id: entry.id,
          title: formatReadableText(entry.title),
          summary: formatReadableText(entry.summary),
          module: entry.module,
          author: entry.author,
          statusLabel:
            viewMode === 'reminders'
              ? entry.status === 'in_progress'
                ? '推进中'
                : '待跟进提醒'
              : undefined,
          highlights: entry.highlights
            .map((hl) => formatReadableText(hl))
            .filter(Boolean),
        });
        catMap.set(entry.category, list);
      }

      const categories: RoadmapCategoryBranch[] = [];
      for (const cat of CATEGORY_ORDER) {
        const list = catMap.get(cat);
        if (list && list.length > 0) {
          categories.push({
            category: cat,
            label: categoryLabel(cat),
            entries: list,
          });
        }
      }

      return {
        date,
        weekday: getWeekdayLabel(date),
        totalCount: dayEntries.length,
        categories,
      };
    });
  }, [activeEntries, viewMode]);

  const today = todayIsoDate();

  if (loading) {
    return (
      <section aria-label="系统已交付变更目录加载中" className="py-2 space-y-4">
        <div className="h-6 w-44 rounded bg-surface-3/50 animate-pulse" />
        <div className="space-y-3 pl-6 border-l border-border-strong">
          <div className="h-5 w-48 rounded bg-surface-3/45 animate-pulse" />
          <div className="space-y-2.5 pl-8 border-l border-border-strong">
            <div className="h-4 w-3/4 rounded bg-surface-3/40 animate-pulse" />
            <div className="h-4 w-2/3 rounded bg-surface-3/35 animate-pulse" />
            <div className="h-4 w-1/2 rounded bg-surface-3/30 animate-pulse" />
          </div>
        </div>
      </section>
    );
  }

  return (
    <section aria-label="项目已交付变更目录树" className="py-1 sm:py-2 space-y-7">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <GlassRadioGroup
          ariaLabel="更新日志与待办提醒切换"
          value={viewMode}
          onChange={(val) => setViewMode(val)}
          numeric
          options={[
            { value: 'delivered', label: `已交付变更 · ${deliveredEntries.length}` },
            { value: 'reminders', label: `后续待办提醒 · ${reminderEntries.length}` },
          ]}
        />
        {viewMode === 'reminders' && (
          <span className="wb-meta">
            汇总已记录的潜在风险、性能优化与演进事项，便于后续迭代逐项核销
          </span>
        )}
      </div>

      {dateTreeNodes.length === 0 ? (
        <div className="py-6 space-y-1.5">
          <h2 className="wb-mono text-[16px] font-medium text-ink-900">roadmap/</h2>
          <p className="wb-body text-ink-600">
            {viewMode === 'delivered' ? '暂无已交付的系统变更记录。' : '暂无后续待跟进提醒事项。'}
          </p>
        </div>
      ) : (
        <RoadmapFileTree groups={dateTreeNodes} today={today} />
      )}
    </section>
  );
};

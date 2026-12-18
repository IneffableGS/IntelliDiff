import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Search, ArrowRight, X } from 'lucide-react';
import {
  SIDEBAR_NAV_ITEMS,
  SIDEBAR_PRIMARY_CTA,
  type SidebarNavItem,
} from './SidebarNav';
import { canRoleCreateCompare, filterNavItemsByRole } from '../utils/navPolicy';
import { SIDEBAR_GROUP_LABELS } from '../config/navigationRegistry';

export interface CommandPaletteModalProps {
  open: boolean;
  userRole?: string;
  onClose: () => void;
  onSelectItem: (item: SidebarNavItem) => void;
}

const GROUP_TAG: Record<string, string> = SIDEBAR_GROUP_LABELS;

export const CommandPaletteModal: React.FC<CommandPaletteModalProps> = ({
  open,
  userRole,
  onClose,
  onSelectItem,
}) => {
  const [query, setQuery] = useState('');
  const [activeIndex, setActiveIndex] = useState(0);
  const inputRef = useRef<HTMLInputElement | null>(null);

  const allItems = useMemo(() => {
    const base = filterNavItemsByRole(SIDEBAR_NAV_ITEMS, userRole);
    return canRoleCreateCompare(userRole) ? [SIDEBAR_PRIMARY_CTA, ...base] : base;
  }, [userRole]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return allItems;
    return allItems.filter(
      (item) =>
        item.label.toLowerCase().includes(q) ||
        item.shortHint.toLowerCase().includes(q) ||
        item.path.toLowerCase().includes(q) ||
        (item.aliases || []).some((a) => a.toLowerCase().includes(q)) ||
        (GROUP_TAG[item.group] || '').toLowerCase().includes(q)
    );
  }, [allItems, query]);

  useEffect(() => {
    if (!open) return;
    setQuery('');
    setActiveIndex(0);
    window.setTimeout(() => inputRef.current?.focus(), 20);
  }, [open]);

  useEffect(() => {
    if (activeIndex >= filtered.length) {
      setActiveIndex(0);
    }
  }, [filtered.length, activeIndex]);

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        onClose();
      } else if (e.key === 'ArrowDown') {
        e.preventDefault();
        setActiveIndex((prev) => (filtered.length > 0 ? (prev + 1) % filtered.length : 0));
      } else if (e.key === 'ArrowUp') {
        e.preventDefault();
        setActiveIndex((prev) =>
          filtered.length > 0 ? (prev - 1 + filtered.length) % filtered.length : 0
        );
      } else if (e.key === 'Enter' && filtered[activeIndex]) {
        e.preventDefault();
        onSelectItem(filtered[activeIndex]);
        onClose();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [open, filtered, activeIndex, onClose, onSelectItem]);

  if (!open) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex items-start justify-center pt-[12vh] px-4"
      role="dialog"
      aria-modal="true"
      aria-label="全局快速跳转面板"
    >
      <div className="fixed inset-0 wb-glass-backdrop" onClick={onClose} aria-hidden="true" />
      <div className="relative z-10 w-full max-w-[560px] wb-glass-modal overflow-hidden shadow-xl">
        <div className="flex items-center gap-2.5 px-4 py-3 border-b border-border-strong/75">
          <Search className="w-4 h-4 text-ink-500 shrink-0" />
          <input
            ref={inputRef}
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="输入工作台、任务中心、保单核验或设置名称…"
            className="flex-1 bg-transparent text-[14px] text-ink-900 placeholder:text-ink-400 focus:outline-none"
          />
          <button
            type="button"
            onClick={onClose}
            className="p-1 text-ink-500 hover:text-ink-900 rounded-[2px]"
            aria-label="关闭快速跳转"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="max-h-[360px] overflow-y-auto py-1.5">
          {filtered.length === 0 ? (
            <div className="px-4 py-8 text-center text-[13px] text-ink-500">
              未找到匹配的功能入口
            </div>
          ) : (
            filtered.map((item, idx) => {
              const Icon = item.icon;
              const isSelected = idx === activeIndex;
              return (
                <button
                  key={item.id}
                  type="button"
                  onMouseEnter={() => setActiveIndex(idx)}
                  onClick={() => {
                    onSelectItem(item);
                    onClose();
                  }}
                  className={`w-full px-4 py-2.5 flex items-center justify-between gap-3 text-left transition-colors ${
                    isSelected ? 'bg-brand-50/90 text-brand-700' : 'text-ink-800 hover:bg-surface-2/60'
                  }`}
                >
                  <div className="flex items-center gap-3 min-w-0">
                    <Icon className="w-4 h-4 shrink-0 text-brand-600" />
                    <div className="min-w-0">
                      <div className="text-[13.5px] font-medium truncate">{item.label}</div>
                      <div className="text-[12px] text-ink-500 truncate">{item.shortHint}</div>
                    </div>
                  </div>
                  <div className="flex items-center gap-2 shrink-0">
                    <span className="text-[11.5px] text-ink-400">{GROUP_TAG[item.group]}</span>
                    {isSelected && <ArrowRight className="w-3.5 h-3.5 text-brand-600" />}
                  </div>
                </button>
              );
            })
          )}
        </div>

        <div className="px-4 py-2 border-t border-border-subtle/80 bg-surface-1/60 flex items-center justify-between text-[12px] text-ink-500">
          <span>↑↓ 选择 · Enter 跳转 · Esc 关闭</span>
          <span className="wb-mono">Ctrl+K</span>
        </div>
      </div>
    </div>
  );
};

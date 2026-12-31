import React from 'react';
import { Loader2, Square } from 'lucide-react';

export interface StopCompareButtonProps {
  onStop: () => void;
  cancelling?: boolean;
  disabled?: boolean;
  size?: 'sm' | 'md';
  label?: string;
  cancellingLabel?: string;
  title?: string;
  className?: string;
}

/**
 * Unified active-cancellation trigger shared across all IntelliDiff comparison workbenches
 * (PDF, Image, Text, Markdown, JSON/XML/YAML/CSV, Code).
 *
 * Follows DESIGN.md: `.wb-btn-danger-ghost` (3px micro-radius, cherry red `#D2042D`, >= 12px).
 */
export const StopCompareButton: React.FC<StopCompareButtonProps> = ({
  onStop,
  cancelling = false,
  disabled = false,
  size = 'md',
  label = '停止对比',
  cancellingLabel = '正在停止…',
  title = '主动停止当前正在执行的对比任务并释放后端资源',
  className = '',
}) => {
  const sizeClass =
    size === 'sm' ? 'h-8 px-2.5 text-[12px]' : 'h-9 px-3.5 text-[13px]';
  return (
    <button
      type="button"
      onClick={onStop}
      disabled={disabled || cancelling}
      aria-busy={cancelling}
      title={title}
      data-testid="stop-compare-button"
      className={`wb-btn-danger-ghost inline-flex items-center gap-1.5 shrink-0 ${sizeClass} ${className}`.trim()}
    >
      {cancelling ? (
        <Loader2 className="w-3.5 h-3.5 animate-spin shrink-0" />
      ) : (
        <Square className="w-3.5 h-3.5 fill-current shrink-0" />
      )}
      <span>{cancelling ? cancellingLabel : label}</span>
    </button>
  );
};

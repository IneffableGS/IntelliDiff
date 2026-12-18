import React, { useEffect } from 'react';
import { createPortal } from 'react-dom';
import { X } from 'lucide-react';
import { AuditLogsView } from './AuditLogsView';

export const AuditLogsModal: React.FC<{
  open: boolean;
  onClose: () => void;
}> = ({ open, onClose }) => {
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, onClose]);

  if (!open || typeof document === 'undefined') return null;

  return createPortal(
    <div
      className="fixed inset-0 z-50 wb-glass-backdrop flex items-center justify-center p-4"
      role="dialog"
      aria-modal="true"
      aria-label="操作审计日志"
      onClick={onClose}
    >
      <div
        className="wb-glass-modal text-ink-800 w-full max-w-5xl max-h-[86vh] flex flex-col overflow-hidden"
        onClick={(e) => e.stopPropagation()}
      >
        <AuditLogsView
          variant="modal"
          active={open}
          headerRightSlot={
            <button
              type="button"
              onClick={onClose}
              className="wb-btn-ghost"
              aria-label="关闭操作审计日志"
            >
              <X className="w-4 h-4" />
            </button>
          }
        />
      </div>
    </div>,
    document.body
  );
};

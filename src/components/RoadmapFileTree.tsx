import React from 'react';
import { RoadmapCategory } from '../types/roadmap';

export interface RoadmapDeliveredItem {
  id: string;
  title: string;
  summary: string;
  module: string;
  author: string;
  statusLabel?: string;
  highlights: string[];
}

export interface RoadmapCategoryBranch {
  category: RoadmapCategory;
  label: string;
  entries: RoadmapDeliveredItem[];
}

export interface RoadmapDateTreeNode {
  date: string;
  weekday: string;
  totalCount: number;
  categories: RoadmapCategoryBranch[];
}

interface RoadmapFileTreeProps {
  groups: RoadmapDateTreeNode[];
  today: string;
}

function parseUtcDate(isoDate: string): number | null {
  const parts = isoDate.split('-').map(Number);
  if (parts.length !== 3 || parts.some((n) => Number.isNaN(n))) return null;
  return Date.UTC(parts[0], parts[1] - 1, parts[2]);
}

function formatRelativeDateLabel(dateIso: string, todayIso: string): string {
  const targetMs = parseUtcDate(dateIso);
  const todayMs = parseUtcDate(todayIso);
  if (targetMs === null || todayMs === null) return '';

  const diffDays = Math.round((todayMs - targetMs) / 86_400_000);
  if (diffDays === 0) return 'today';
  if (diffDays === 1) return 'yesterday';
  if (diffDays === -1) return 'tomorrow';
  if (diffDays < -1) return `in ${Math.abs(diffDays)} days`;
  if (diffDays < 7) return `${diffDays} days ago`;
  if (diffDays < 14) return 'last week';
  if (diffDays < 28) return `${Math.floor(diffDays / 7)} weeks ago`;
  if (diffDays < 60) return 'last month';
  if (diffDays < 365) {
    const months = Math.min(11, Math.floor(diffDays / 30));
    return `${months} months ago`;
  }
  const years = Math.floor(diffDays / 365);
  return years === 1 ? 'last year' : `${years} years ago`;
}

export const RoadmapFileTree: React.FC<RoadmapFileTreeProps> = ({
  groups,
  today,
}) => {
  const visibleGroups = groups.filter((group) => group.totalCount > 0);
  return (
    <div className="wb-filetree" aria-label="系统已交付开发历史目录树">
      {visibleGroups.map((group) => {
        const isToday = group.date === today;
        const relativeLabel = formatRelativeDateLabel(group.date, today);
        return (
          <article key={group.date} className="wb-filetree-day">
            {/* L1: Date (0px) */}
            <h3 className="wb-filetree-date">
              <span>{group.date}</span>
              {relativeLabel && (
                <span
                  className={`wb-filetree-relative-date${isToday ? ' is-today' : ''}`}
                >
                  {relativeLabel}
                </span>
              )}
            </h3>

            {/* L2: Development Categories (32px) */}
            <ul className="wb-filetree-level" data-level="2">
              {group.categories.map((catBranch) => (
                <li
                  key={`${group.date}-${catBranch.category}`}
                  className="wb-filetree-node"
                >
                  <div className="wb-filetree-node-body">
                    <div
                      className="wb-filetree-category"
                      data-category={catBranch.category}
                    >
                      {catBranch.label}
                    </div>
                  </div>

                {/* L3: Specific Delivered Development Items (64px) */}
                <ul className="wb-filetree-level" data-level="3">
                  {catBranch.entries.map((entry) => (
                    <li key={entry.id} className="wb-filetree-node">
                      <div className="wb-filetree-node-body">
                        <div className="wb-filetree-item-title break-words flex flex-wrap items-center gap-2">
                          <span>{entry.title}</span>
                          {entry.statusLabel && (
                            <span className="wb-badge wb-badge-brand">{entry.statusLabel}</span>
                          )}
                        </div>
                        {entry.summary && (
                          <p className="wb-filetree-item-summary break-words">
                            {entry.summary}
                          </p>
                        )}
                      </div>

                      {/* L4: Granular Change Breakdown (96px) */}
                      {entry.highlights.length > 0 && (
                        <ul className="wb-filetree-level" data-level="4">
                          {entry.highlights.map((hl, idx) => (
                            <li
                              key={`${entry.id}-hl-${idx}`}
                              className="wb-filetree-node"
                            >
                              <div className="wb-filetree-node-body">
                                <span className="wb-filetree-detail block break-words">
                                  {hl}
                                </span>
                              </div>
                            </li>
                          ))}
                        </ul>
                      )}
                    </li>
                  ))}
                </ul>
              </li>
            ))}
            </ul>
          </article>
        );
      })}
    </div>
  );
};

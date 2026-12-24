import test from 'node:test';
import assert from 'node:assert/strict';
import {
  computeRailMetricsFromRects,
  resolveRailTargetKey,
} from './sidebarRailMath';
import type { SidebarNavGroupId } from './navPolicy';

const ALL_OPEN: Record<SidebarNavGroupId, boolean> = {
  home: false,
  compare: false,
  verify: false,
  tasks: false,
  quality: false,
  system: false,
  help: false,
};

test('resolveRailTargetKey anchors to active item, falls back to collapsed group header, and hides on CTA', () => {
  // Active item in open group
  assert.equal(
    resolveRailTargetKey({
      activeItem: { id: 'compare-code', group: 'compare' },
      ctaActive: false,
      isCompact: false,
      groupCollapsed: ALL_OPEN,
    }),
    'item:compare-code'
  );

  // Active item inside a collapsed group (expanded sidebar) -> smoothly parks on group header
  assert.equal(
    resolveRailTargetKey({
      activeItem: { id: 'tasks-history', group: 'tasks' },
      ctaActive: false,
      isCompact: false,
      groupCollapsed: { ...ALL_OPEN, tasks: true },
    }),
    'group:tasks'
  );

  // In collapsed icon-only sidebar (isCompact=true), groups are not folded -> anchors directly to item
  assert.equal(
    resolveRailTargetKey({
      activeItem: { id: 'tasks-history', group: 'tasks' },
      ctaActive: false,
      isCompact: true,
      groupCollapsed: { ...ALL_OPEN, tasks: true },
    }),
    'item:tasks-history'
  );

  // Standalone primary CTA (/compare/new) active -> hides vertical list rail cleanly
  assert.equal(
    resolveRailTargetKey({
      activeItem: { id: 'compare-workspace', group: 'compare' },
      ctaActive: true,
      isCompact: false,
      groupCollapsed: ALL_OPEN,
    }),
    null
  );
});

test('computeRailMetricsFromRects computes exact relative top & height and handles missing targets safely', () => {
  const m = computeRailMetricsFromRects(
    { top: 140, height: 640 },
    { top: 282.5, height: 34 },
    'item:compare-text'
  );
  assert.deepEqual(m, {
    top: 142.5,
    height: 34,
    visible: true,
    targetKey: 'item:compare-text',
  });

  // Invalid / hidden target gracefully hides glider
  const hidden = computeRailMetricsFromRects(
    { top: 140, height: 640 },
    { top: 0, height: 0 },
    'item:compare-text'
  );
  assert.equal(hidden.visible, false);
  assert.equal(hidden.targetKey, null);
});

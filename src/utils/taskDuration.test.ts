import test from 'node:test';
import assert from 'node:assert/strict';
import {
  computeTaskElapsedMs,
  formatTaskDuration,
  isTaskRunningStatus,
  parseUtcTimestampMs,
} from './taskDuration';

test('parseUtcTimestampMs handles Z, explicit offsets, and naive UTC timestamps', () => {
  const z = parseUtcTimestampMs('2026-12-21T03:00:00Z');
  const plusZero = parseUtcTimestampMs('2026-12-21T03:00:00+00:00');
  const naive = parseUtcTimestampMs('2026-12-21T03:00:00');
  const spaced = parseUtcTimestampMs('2026-12-21 03:00:00');

  assert.ok(z !== null);
  assert.equal(plusZero, z);
  assert.equal(naive, z);
  assert.equal(spaced, z);
  assert.equal(parseUtcTimestampMs(null), null);
  assert.equal(parseUtcTimestampMs(''), null);
});

test('isTaskRunningStatus detects both uppercase batch and lowercase unified active states', () => {
  assert.equal(isTaskRunningStatus('RUNNING'), true);
  assert.equal(isTaskRunningStatus('QUEUED'), true);
  assert.equal(isTaskRunningStatus('running'), true);
  assert.equal(isTaskRunningStatus('queued'), true);
  assert.equal(isTaskRunningStatus('PENDING'), true);
  assert.equal(isTaskRunningStatus('COMPLETED'), false);
  assert.equal(isTaskRunningStatus('succeeded'), false);
  assert.equal(isTaskRunningStatus('FAILED'), false);
  assert.equal(isTaskRunningStatus('CANCELLED'), false);
});

test('computeTaskElapsedMs anchors running tasks to backend start time and clamps negative skew', () => {
  const start = '2026-12-21T03:00:00Z';
  const startMs = Date.parse(start);

  assert.equal(
    computeTaskElapsedMs({
      status: 'RUNNING',
      startedAt: start,
      durationMs: 0,
      nowMs: startMs + 42_500,
    }),
    42_500
  );

  // Clock skew protection (client clock slightly behind server)
  assert.equal(
    computeTaskElapsedMs({
      status: 'running',
      startedAt: start,
      nowMs: startMs - 1500,
    }),
    0
  );
});

test('computeTaskElapsedMs uses backend durationMs or finishedAt delta once completed', () => {
  assert.equal(
    computeTaskElapsedMs({
      status: 'COMPLETED',
      startedAt: '2026-12-21T03:00:00Z',
      finishedAt: '2026-12-21T03:02:05Z',
      durationMs: 124_800,
    }),
    124_800
  );

  assert.equal(
    computeTaskElapsedMs({
      status: 'succeeded',
      createdAt: '2026-12-21T03:00:00Z',
      finishedAt: '2026-12-21T03:01:30Z',
    }),
    90_000
  );
});

test('formatTaskDuration formats both live ticking and terminal total durations cleanly', () => {
  assert.equal(formatTaskDuration(null), '—');
  assert.equal(formatTaskDuration(12_400, { live: true }), '12s');
  assert.equal(formatTaskDuration(125_000, { live: true }), '2m 05s');
  assert.equal(formatTaskDuration(3_792_000, { live: true }), '1h 03m 12s');

  assert.equal(formatTaskDuration(420), '420ms');
  assert.equal(formatTaskDuration(2_350), '2.4s');
  assert.equal(formatTaskDuration(119_600), '2m 0s');
  assert.equal(formatTaskDuration(125_000), '2m 5s');
  assert.equal(formatTaskDuration(3_792_000), '1h 3m 12s');

  // Active vs terminal state transitions
  assert.equal(isTaskRunningStatus('CANCELLING'), true);
  assert.equal(isTaskRunningStatus('INTERRUPTED'), false);
  assert.equal(isTaskRunningStatus('COMPLETED_WITH_ERRORS'), false);
  assert.equal(isTaskRunningStatus('SKIPPED'), false);
});

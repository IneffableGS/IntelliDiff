import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { resolveDocumentAiReadiness } from './documentAiReadiness';
import type {
  DocumentAICircuitBreakerSnapshot,
  DocumentAIConfigPublic,
  DocumentAIHealthSnapshot,
  DocumentAILimiterSnapshot,
} from '../types/documentAi';

const BASE_CFG: DocumentAIConfigPublic = {
  enabled: true,
  mode: 'shadow',
  provider: 'paddleocr_vl',
  configured: true,
  baseUrlConfigured: true,
  authConfigured: false,
  profile: 'lightweight',
  modelVersion: 'paddleocr-vl-1.8-offline',
  batchAllowed: false,
  vlAllowedInSync: false,
  maxConcurrency: 1,
  queueMaxsize: 4,
  maxPagesPerTask: 3,
  maxImagePixels: 4_000_000,
  maxPayloadBytes: 8_388_608,
  healthTimeoutSeconds: 5,
  queueTimeoutSeconds: 10,
  lightweightTimeoutSeconds: 30,
  vlTimeoutSeconds: 180,
  cbFailureThreshold: 3,
  cbRecoverySeconds: 120,
  cacheEnabled: true,
  cacheTtlSeconds: 86400,
  cacheMaxEntries: 256,
  configHash: 'abc123',
  contractVerification: {
    verified: false,
    reason: 'pending',
    expectedFingerprint: 'fp1',
  },
};

const BASE_HEALTH: DocumentAIHealthSnapshot = {
  reachable: true,
  healthy: true,
  provider: 'paddleocr_vl',
  endpointConfigured: true,
  activeProfile: 'lightweight',
  expectedProfile: 'lightweight',
  profileMatches: true,
  modelVersion: 'paddleocr-vl-1.8-offline',
  latencyMs: 12,
  statusCode: 200,
  error: '',
  checkedAt: '2026-12-29T00:00:00Z',
};

const BASE_CB: DocumentAICircuitBreakerSnapshot = {
  state: 'closed',
  consecutiveFailures: 0,
  failureThreshold: 3,
  recoverySeconds: 120,
  remainingSeconds: 0,
  tripCount: 0,
  lastFailureReason: '',
};

const BASE_LIMITER: DocumentAILimiterSnapshot = {
  maxConcurrency: 1,
  inFlight: 0,
  queueSize: 0,
  queueMaxsize: 4,
  remoteBusyUncertain: false,
  remoteBusyReason: '',
  rejectedQueueFull: 0,
  rejectedQueueTimeout: 0,
  rejectedServerBusy: 0,
  crossProcessLockConfigured: true,
};

test('resolveDocumentAiReadiness distinguishes all 11 governance & profile states honestly (DEF-08)', () => {
  assert.equal(resolveDocumentAiReadiness({ ...BASE_CFG, enabled: false }, BASE_HEALTH, BASE_CB, BASE_LIMITER).code, 'disabled');
  assert.equal(resolveDocumentAiReadiness({ ...BASE_CFG, configured: false }, BASE_HEALTH, BASE_CB, BASE_LIMITER).code, 'unconfigured');
  assert.equal(
    resolveDocumentAiReadiness(BASE_CFG, BASE_HEALTH, BASE_CB, { ...BASE_LIMITER, remoteBusyUncertain: true }).code,
    'remote_uncertain'
  );
  assert.equal(
    resolveDocumentAiReadiness(BASE_CFG, BASE_HEALTH, { ...BASE_CB, state: 'open', remainingSeconds: 60 }, BASE_LIMITER).code,
    'circuit_open'
  );
  assert.equal(
    resolveDocumentAiReadiness(BASE_CFG, { ...BASE_HEALTH, reachable: false, healthy: false }, BASE_CB, BASE_LIMITER).code,
    'unreachable'
  );
  assert.equal(
    resolveDocumentAiReadiness(BASE_CFG, { ...BASE_HEALTH, reachable: true, healthy: false }, BASE_CB, BASE_LIMITER).code,
    'unhealthy'
  );
  const mismatch = resolveDocumentAiReadiness(
    { ...BASE_CFG, profile: 'vl' },
    { ...BASE_HEALTH, activeProfile: 'lightweight', profileMatches: false },
    BASE_CB,
    BASE_LIMITER
  );
  assert.equal(mismatch.code, 'profile_mismatch');
  assert.equal(mismatch.tone, 'danger');

  const unknown = resolveDocumentAiReadiness(
    BASE_CFG,
    { ...BASE_HEALTH, activeProfile: null, profileMatches: null },
    BASE_CB,
    BASE_LIMITER
  );
  assert.equal(unknown.code, 'profile_unknown');
  assert.equal(unknown.tone, 'warning');

  assert.equal(
    resolveDocumentAiReadiness(BASE_CFG, BASE_HEALTH, BASE_CB, { ...BASE_LIMITER, inFlight: 1 }).code,
    'busy'
  );
  assert.equal(
    resolveDocumentAiReadiness(BASE_CFG, BASE_HEALTH, BASE_CB, BASE_LIMITER).code,
    'ready_unverified_contract'
  );
  const ready = resolveDocumentAiReadiness(
    {
      ...BASE_CFG,
      contractVerification: { verified: true, reason: 'verified', expectedFingerprint: 'fp1' },
    },
    BASE_HEALTH,
    BASE_CB,
    BASE_LIMITER
  );
  assert.equal(ready.code, 'ready');
  assert.equal(ready.tone, 'success');
});

test('DocumentAiStatusPanel omits raw server paths and restricts active /health probe button to admins (DEF-11/DEF-12)', () => {
  const panelSrc = fs.readFileSync(
    path.resolve(process.cwd(), 'src/components/DocumentAiStatusPanel.tsx'),
    'utf-8'
  );
  assert.ok(!panelSrc.includes('/app/paddleocr-vl'), 'Must not leak unconfirmed raw server path in UI');
  assert.ok(!panelSrc.includes('4C8G'), 'Must not hardcode unconfirmed 4C8G spec in UI');
  assert.ok(panelSrc.includes('{canAdmin && (') && panelSrc.includes('fetchStatus(true)'));
});

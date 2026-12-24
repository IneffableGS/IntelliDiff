import test from 'node:test';
import assert from 'node:assert/strict';
import {
  ACTIVE_MAIN_GROUPS,
  ACTIVE_NAVIGATION_ENTRIES,
  DEFAULT_SIDEBAR_GROUP_COLLAPSE,
  NAVIGATION_REGISTRY,
  PLANNED_NAVIGATION_ENTRIES,
  TARGET_CAPABILITY_DOMAINS,
  checkRouteAccess,
  getRouteBreadcrumb,
  resolveNavigationEntryByPath,
} from './navigationRegistry';
import {
  ANALYTICS_ALIAS_PATH,
  BATCH_JOBS_PATH,
  COMPARE_NEW_PATH,
  COMPARE_PDF_PATH,
  CONTRACTS_ALIAS_PATH,
  EVIDENCE_PATH,
  HELP_GUIDE_PATH,
  HOME_ALIAS_PATH,
  HOME_PATH,
  OVERVIEW_ALIAS_PATH,
  QUALITY_ANALYTICS_PATH,
  REPORT_PREVIEW_PATH,
  REPORTS_PATH,
  SETTINGS_ALERTS_PATH,
  SETTINGS_AUDIT_PATH,
  SETTINGS_DATASOURCES_PATH,
  SETTINGS_DIAGNOSTICS_PATH,
  SETTINGS_PATH,
  SETTINGS_RULES_PATH,
  SETTINGS_USERS_PATH,
  TASKS_BATCH_PATH,
  TASKS_HISTORY_PATH,
  TASKS_PATH,
  TASKS_SCHEDULES_PATH,
  VERIFICATION_RECORDS_PATH,
  VERIFY_MANUAL_PATH,
  VERIFY_POLICY_PATH,
  settingsSectionFromPath,
  tabFromPath,
} from '../workbenchRoutes';

test('Target taxonomy declares all 7 enterprise domains plus auxiliary help domain with help collapsed by default', () => {
  const domainIds = TARGET_CAPABILITY_DOMAINS.map((d) => d.id);
  assert.deepEqual(domainIds, [
    'overview',
    'compare',
    'verify',
    'tasks',
    'review',
    'quality',
    'system',
    'help',
  ]);
  assert.deepEqual(ACTIVE_MAIN_GROUPS, ['compare', 'verify', 'tasks', 'quality', 'system']);
  assert.equal(DEFAULT_SIDEBAR_GROUP_COLLAPSE.help, true);
  assert.equal(DEFAULT_SIDEBAR_GROUP_COLLAPSE.compare, false);
});

test('Active navigation entries have unique IDs & paths and never leak planned P0-P3 capabilities', () => {
  const ids = new Set<string>();
  const paths = new Set<string>();
  for (const entry of ACTIVE_NAVIGATION_ENTRIES) {
    assert.equal(entry.status, 'active');
    assert.equal(entry.phase, 'implemented');
    assert.ok(!ids.has(entry.id), `Duplicate active nav id: ${entry.id}`);
    assert.ok(!paths.has(entry.path), `Duplicate active nav path: ${entry.path}`);
    ids.add(entry.id);
    paths.add(entry.path);
  }
  assert.ok(PLANNED_NAVIGATION_ENTRIES.length >= 7, 'Planned P0-P3 capabilities must remain registered');
  for (const planned of PLANNED_NAVIGATION_ENTRIES) {
    assert.ok(planned.featureFlag, `Planned entry ${planned.id} must declare a featureFlag`);
    assert.equal(checkRouteAccess(planned.path, 'admin').allowed, false);
    assert.equal(checkRouteAccess(planned.path, 'admin').reason, 'planned_capability');
  }
  const activeLabels = ACTIVE_NAVIGATION_ENTRIES.map((e) => e.label);
  assert.ok(activeLabels.includes('首页'), 'Home entry must be active');
  assert.ok(!activeLabels.includes('工作总览'), 'Must not duplicate 首页 and 工作总览');
});

test('Legacy route aliases resolve losslessly to canonical reorganized domains', () => {
  assert.equal(resolveNavigationEntryByPath(HOME_PATH)?.id, 'home');
  assert.equal(resolveNavigationEntryByPath(HOME_ALIAS_PATH)?.path, HOME_PATH);
  assert.equal(resolveNavigationEntryByPath(OVERVIEW_ALIAS_PATH)?.path, HOME_PATH);
  assert.equal(resolveNavigationEntryByPath(COMPARE_PDF_PATH)?.id, 'compare-workspace');
  assert.equal(resolveNavigationEntryByPath(BATCH_JOBS_PATH)?.path, TASKS_BATCH_PATH);
  assert.equal(resolveNavigationEntryByPath(TASKS_HISTORY_PATH)?.path, TASKS_PATH);
  assert.equal(resolveNavigationEntryByPath(ANALYTICS_ALIAS_PATH)?.path, QUALITY_ANALYTICS_PATH);
  assert.equal(resolveNavigationEntryByPath(CONTRACTS_ALIAS_PATH)?.path, VERIFICATION_RECORDS_PATH);
  assert.equal(resolveNavigationEntryByPath(EVIDENCE_PATH)?.path, VERIFICATION_RECORDS_PATH);
  assert.equal(resolveNavigationEntryByPath(REPORT_PREVIEW_PATH)?.path, REPORTS_PATH);

  // All canonical & legacy paths resolve to valid tabs
  for (const p of [
    HOME_PATH,
    HOME_ALIAS_PATH,
    OVERVIEW_ALIAS_PATH,
    COMPARE_PDF_PATH,
    COMPARE_NEW_PATH,
    VERIFY_POLICY_PATH,
    VERIFY_MANUAL_PATH,
    TASKS_PATH,
    TASKS_HISTORY_PATH,
    TASKS_BATCH_PATH,
    BATCH_JOBS_PATH,
    TASKS_SCHEDULES_PATH,
    QUALITY_ANALYTICS_PATH,
    ANALYTICS_ALIAS_PATH,
    VERIFICATION_RECORDS_PATH,
    REPORTS_PATH,
    REPORT_PREVIEW_PATH,
    EVIDENCE_PATH,
    CONTRACTS_ALIAS_PATH,
    SETTINGS_PATH,
    SETTINGS_RULES_PATH,
    SETTINGS_DATASOURCES_PATH,
    SETTINGS_ALERTS_PATH,
    SETTINGS_AUDIT_PATH,
    SETTINGS_USERS_PATH,
    SETTINGS_DIAGNOSTICS_PATH,
  ]) {
    assert.ok(tabFromPath(p) !== null, `Route ${p} must map to a valid WorkbenchTab`);
  }

  assert.equal(settingsSectionFromPath(SETTINGS_RULES_PATH), 'rules');
  assert.equal(settingsSectionFromPath(SETTINGS_DATASOURCES_PATH), 'datasources');
  assert.equal(settingsSectionFromPath(SETTINGS_ALERTS_PATH), 'alerts');
  assert.equal(settingsSectionFromPath(SETTINGS_DIAGNOSTICS_PATH), 'diagnostics');
  assert.equal(settingsSectionFromPath(TASKS_SCHEDULES_PATH), 'schedules');
  assert.equal(settingsSectionFromPath(SETTINGS_PATH), 'all');
});

test('Direct-URL RBAC route guard blocks unauthorized roles across viewer / reviewer / admin', () => {
  // Viewer: can access read-only views (PDF workspace, tasks, batch, quality, help), blocked from create/verify & admin
  assert.equal(checkRouteAccess(HOME_PATH, 'viewer').allowed, true);
  assert.equal(checkRouteAccess(COMPARE_PDF_PATH, 'viewer').allowed, true);
  assert.equal(checkRouteAccess(TASKS_PATH, 'viewer').allowed, true);
  assert.equal(checkRouteAccess(TASKS_BATCH_PATH, 'viewer').allowed, true);
  assert.equal(checkRouteAccess(QUALITY_ANALYTICS_PATH, 'viewer').allowed, true);
  assert.equal(checkRouteAccess(VERIFICATION_RECORDS_PATH, 'viewer').allowed, true);
  assert.equal(checkRouteAccess(EVIDENCE_PATH, 'viewer').allowed, true);
  assert.equal(checkRouteAccess(HELP_GUIDE_PATH, 'viewer').allowed, true);

  assert.equal(checkRouteAccess(COMPARE_NEW_PATH, 'viewer').allowed, false);
  assert.equal(checkRouteAccess(COMPARE_NEW_PATH, 'viewer').reason, 'forbidden_role');
  assert.equal(checkRouteAccess(VERIFY_POLICY_PATH, 'viewer').allowed, false);
  assert.equal(checkRouteAccess(VERIFY_MANUAL_PATH, 'viewer').allowed, false);
  assert.equal(checkRouteAccess(SETTINGS_PATH, 'viewer').allowed, false);
  assert.equal(checkRouteAccess(SETTINGS_AUDIT_PATH, 'viewer').allowed, false);
  assert.equal(checkRouteAccess(TASKS_SCHEDULES_PATH, 'viewer').allowed, false);

  // Reviewer: can access compare & verify, blocked from admin settings & schedules
  assert.equal(checkRouteAccess(COMPARE_NEW_PATH, 'reviewer').allowed, true);
  assert.equal(checkRouteAccess(VERIFY_POLICY_PATH, 'reviewer').allowed, true);
  assert.equal(checkRouteAccess(VERIFY_MANUAL_PATH, 'reviewer').allowed, true);
  assert.equal(checkRouteAccess(SETTINGS_RULES_PATH, 'reviewer').allowed, false);
  assert.equal(checkRouteAccess(SETTINGS_AUDIT_PATH, 'reviewer').allowed, false);
  assert.equal(checkRouteAccess(TASKS_SCHEDULES_PATH, 'reviewer').allowed, false);

  // Auditor: read-only access to audit logs & quality/records, blocked from compare/verify & admin config
  assert.equal(checkRouteAccess(SETTINGS_AUDIT_PATH, 'auditor').allowed, true);
  assert.equal(checkRouteAccess(VERIFICATION_RECORDS_PATH, 'auditor').allowed, true);
  assert.equal(checkRouteAccess(COMPARE_NEW_PATH, 'auditor').allowed, false);
  assert.equal(checkRouteAccess(VERIFY_POLICY_PATH, 'auditor').allowed, false);
  assert.equal(checkRouteAccess(SETTINGS_RULES_PATH, 'auditor').allowed, false);
  assert.equal(checkRouteAccess(SETTINGS_USERS_PATH, 'auditor').allowed, false);

  // Admin: can access all active routes
  for (const entry of NAVIGATION_REGISTRY.filter((e) => e.status === 'active')) {
    assert.equal(
      checkRouteAccess(entry.path, 'admin').allowed,
      true,
      `Admin must be allowed to access active route ${entry.path}`
    );
  }
});

test('Breadcrumbs reflect reorganized domain ownership accurately', () => {
  assert.equal(getRouteBreadcrumb(TASKS_BATCH_PATH).domainLabel, '任务中心');
  assert.equal(getRouteBreadcrumb(BATCH_JOBS_PATH).domainLabel, '任务中心');
  assert.equal(getRouteBreadcrumb(VERIFICATION_RECORDS_PATH).domainLabel, '质量与证据');
  assert.equal(getRouteBreadcrumb(QUALITY_ANALYTICS_PATH).domainLabel, '质量与证据');
  assert.equal(getRouteBreadcrumb(EVIDENCE_PATH).domainLabel, '质量与证据');
  assert.equal(getRouteBreadcrumb(REPORTS_PATH).domainLabel, '质量与证据');
  assert.equal(getRouteBreadcrumb(SETTINGS_AUDIT_PATH).domainLabel, '系统管理');
  assert.equal(getRouteBreadcrumb(VERIFY_MANUAL_PATH).domainLabel, '业务核验');
  assert.equal(getRouteBreadcrumb(HELP_GUIDE_PATH).domainLabel, '帮助与文档');
});

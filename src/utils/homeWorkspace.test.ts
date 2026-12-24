import test from 'node:test';
import assert from 'node:assert/strict';
import {
  COMPARE_NEW_PATH,
  COMPARE_PDF_PATH,
  HOME_ALIAS_PATH,
  HOME_PATH,
  LOGIN_PATH,
  OVERVIEW_ALIAS_PATH,
  TASKS_BATCH_PATH,
  isHomeAliasPath,
  isHomePath,
  isSafeInternalPath,
  routeForFormatFamily,
  tabFromPath,
} from '../workbenchRoutes';

test('Home routes map cleanly and legacy aliases identify for redirect', () => {
  assert.equal(tabFromPath(HOME_PATH), 'home');
  assert.equal(tabFromPath(HOME_ALIAS_PATH), 'home');
  assert.equal(tabFromPath(OVERVIEW_ALIAS_PATH), 'home');
  assert.equal(tabFromPath(COMPARE_PDF_PATH), 'visual');
  assert.equal(routeForFormatFamily('pdf'), COMPARE_PDF_PATH);

  assert.equal(isHomePath(HOME_PATH), true);
  assert.equal(isHomePath(HOME_ALIAS_PATH), true);
  assert.equal(isHomePath(OVERVIEW_ALIAS_PATH), true);
  assert.equal(isHomePath(COMPARE_PDF_PATH), false);

  assert.equal(isHomeAliasPath(HOME_ALIAS_PATH), true);
  assert.equal(isHomeAliasPath(OVERVIEW_ALIAS_PATH), true);
  assert.equal(isHomeAliasPath(HOME_PATH), false);
});

test('Post-login redirect guard strictly permits only valid internal routes', () => {
  assert.equal(isSafeInternalPath(TASKS_BATCH_PATH), true);
  assert.equal(isSafeInternalPath(COMPARE_PDF_PATH), true);
  assert.equal(isSafeInternalPath(COMPARE_NEW_PATH), true);
  assert.equal(isSafeInternalPath('/verification-records'), true);

  assert.equal(isSafeInternalPath(LOGIN_PATH), false);
  assert.equal(isSafeInternalPath('//evil.example/steal'), false);
  assert.equal(isSafeInternalPath('https://evil.example/path'), false);
  assert.equal(isSafeInternalPath('/\\evil'), false);
  assert.equal(isSafeInternalPath('/nonexistent-route'), false);
  assert.equal(isSafeInternalPath(''), false);
  assert.equal(isSafeInternalPath(null), false);
});

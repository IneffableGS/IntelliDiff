import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';

function walkSrcFiles(dir: string, acc: string[] = []): string[] {
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      walkSrcFiles(full, acc);
    } else if (/\.(ts|tsx|css)$/.test(entry.name) && !entry.name.includes('.test.')) {
      acc.push(full);
    }
  }
  return acc;
}

test('U1 governance: zero retired release-blocking copy and zero unauthorized large radii in src/', () => {
  const srcRoot = path.resolve(process.cwd(), 'src');
  const files = walkSrcFiles(srcRoot);
  const copyViolations: string[] = [];
  const radiusViolations: string[] = [];

  for (const file of files) {
    const content = fs.readFileSync(file, 'utf-8');
    const rel = path.relative(process.cwd(), file);
    if (content.includes('严禁上线')) {
      copyViolations.push(rel);
    }
    if (/\brounded-(xl|2xl|3xl)\b/.test(content)) {
      radiusViolations.push(rel);
    }
    if (/(wb-glass-panel|glass-panel|wb-card|wb-glass-well|wb-matrix-wrap)[^"\n]*\brounded-(md|lg)\b/.test(content)) {
      radiusViolations.push(`${rel} (panel radius)`);
    }
    if (/borderRadius\s*:\s*['"]?(?:[5-9]|[1-9]\d)px/.test(content)) {
      radiusViolations.push(`${rel} (inline borderRadius > 4px)`);
    }
  }

  assert.deepEqual(copyViolations, [], `Found retired copy '严禁上线' in: ${copyViolations.join(', ')}`);
  assert.deepEqual(radiusViolations, [], `Found unauthorized large radii in: ${radiusViolations.join(', ')}`);
});

test('Phase 2-3 governance: AppShell + SidebarNav expose all 6 active format routes and MultiFormatWorkbench is mounted', () => {
  const appSrc = fs.readFileSync(path.resolve(process.cwd(), 'src/App.tsx'), 'utf-8');
  const sidebarSrc = fs.readFileSync(path.resolve(process.cwd(), 'src/components/SidebarNav.tsx'), 'utf-8');

  assert.ok(appSrc.includes('<AppShell'), 'App.tsx must render inside reusable AppShell');
  assert.ok(appSrc.includes('<MultiFormatWorkbench'), 'App.tsx must mount MultiFormatWorkbench for non-PDF format routes');
  assert.ok(!appSrc.includes('<DirectoryFloatingPillNav'), 'Retired top DirectoryFloatingPillNav must not be mounted in App.tsx');
  assert.ok(sidebarSrc.includes('SIDEBAR_NAV_ITEMS'), 'SidebarNav must declare SIDEBAR_NAV_ITEMS');
  for (const activeRoute of ['/compare/new', '/compare/image', '/compare/text', '/compare/markdown', '/compare/code', '/compare/structured']) {
    assert.ok(sidebarSrc.includes(activeRoute), `SidebarNav must expose implemented Phase 2-3 route ${activeRoute}`);
  }
  assert.ok(sidebarSrc.includes('w-[248px]'), 'SidebarNav mobile drawer width must match DESIGN.md (248px)');
  assert.ok(!sidebarSrc.includes('PDF 引擎 v3.1 已就绪'), 'SidebarNav must not hardcode engine readiness without backend capability status');
  assert.ok(!sidebarSrc.includes('engineStatusText'), 'SidebarNav must not embed engine connection status in sidebar footer (belongs in System Diagnostics)');
  assert.ok(!sidebarSrc.includes('wb-sidebar-landscape'), 'Business workbench SidebarNav must not mount login-style landscape wallpaper overlays');
  assert.ok(!appSrc.includes('<DirectoryFooter'), 'App.tsx must not mount retired website-style DirectoryFooter on workbench pages');

  const noHeadingBadgeFiles = [
    'src/components/MultiFormatWorkbench.tsx',
    'src/components/ComparisonJsonPanel.tsx',
    'src/components/AiObservabilityPanel.tsx',
    'src/components/EngineV31AuditPanel.tsx',
    'src/components/AuditLogsModal.tsx',
    'src/components/AuditLogsView.tsx',
    'src/components/TaskCenterPanel.tsx',
    'src/components/HelpCenterPanel.tsx',
    'src/components/SystemDiagnosticsSection.tsx',
    'src/components/HomeWorkspace.tsx',
  ];
  for (const rel of noHeadingBadgeFiles) {
    const content = fs.readFileSync(path.resolve(process.cwd(), rel), 'utf-8');
    assert.ok(!content.includes('<GlassIconBadge'), `${rel} must not render decorative GlassIconBadge before headings`);
  }
});

test('Brand governance: IntelliDiff / 瑞智核芯 • 智核比对 naming is consistent across active UI shells', () => {
  const indexHtml = fs.readFileSync(path.resolve(process.cwd(), 'index.html'), 'utf-8');
  const loginSrc = fs.readFileSync(path.resolve(process.cwd(), 'src/components/LoginPage.tsx'), 'utf-8');
  const sidebarSrc = fs.readFileSync(path.resolve(process.cwd(), 'src/components/SidebarNav.tsx'), 'utf-8');
  const footerSrc = fs.readFileSync(path.resolve(process.cwd(), 'src/components/DirectoryPrimitives.tsx'), 'utf-8');
  const inspectorSrc = fs.readFileSync(path.resolve(process.cwd(), 'src/components/viewers/UnifiedDiffInspector.tsx'), 'utf-8');

  assert.ok(indexHtml.includes('<title>瑞智核芯 • 智核比对</title>'), 'index.html title must use 瑞智核芯 • 智核比对');
  assert.ok(loginSrc.includes('瑞智核芯 • 智核比对'), 'LoginPage must display 瑞智核芯 • 智核比对');
  assert.ok(sidebarSrc.includes('wb-sidebar-brand-stack'), 'SidebarNav must use brand stack');
  assert.ok(sidebarSrc.includes('瑞智核芯·智核比对'), 'SidebarNav must display single-line 瑞智核芯·智核比对');
  assert.ok(sidebarSrc.includes('IntelliDiff'), 'SidebarNav must display IntelliDiff');
  assert.ok(sidebarSrc.includes('瑞智核芯 • 智核比对'), 'SidebarNav must keep 瑞智核芯 • 智核比对 in accessible label/title');
  assert.ok(!sidebarSrc.includes('收起边栏</span>'), 'Expanded SidebarNav must not show hover collapse overlay pill');
  assert.ok(sidebarSrc.includes('rui-insurance-logo.svg'), 'Expanded SidebarNav must use vector SVG corporate logo');
  assert.ok(sidebarSrc.includes('rui-insurance-mark.svg'), 'Collapsed SidebarNav must use vector SVG brand mark');
  assert.ok(indexHtml.includes('rui-insurance-mark.svg'), 'index.html favicon must reference vector SVG brand mark');
  assert.ok(fs.existsSync(path.resolve(process.cwd(), 'public/assets/rui-insurance-logo.svg')), 'SVG logo asset must exist');
  assert.ok(fs.existsSync(path.resolve(process.cwd(), 'public/assets/rui-insurance-mark.svg')), 'SVG mark asset must exist');
  assert.ok(footerSrc.includes('瑞智核芯 • 智核比对'), 'DirectoryFooter must display 瑞智核芯 • 智核比对');
  assert.ok(inspectorSrc.includes('IntelliDiff'), 'UnifiedDiffInspector export report must reference IntelliDiff');

  const retiredUI = ['瑞智核芯 • 通用文档比对', '瑞智核芯 • 电子保单核验', '瑞智核芯 • CIVS', 'CIVS 内容对比平台'];
  for (const [name, content] of [
    ['index.html', indexHtml],
    ['LoginPage.tsx', loginSrc],
    ['SidebarNav.tsx', sidebarSrc],
    ['DirectoryPrimitives.tsx', footerSrc],
    ['UnifiedDiffInspector.tsx', inspectorSrc],
  ] as const) {
    for (const token of retiredUI) {
      assert.ok(!content.includes(token), `${name} must not contain retired brand token "${token}"`);
    }
  }
});

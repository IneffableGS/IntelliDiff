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

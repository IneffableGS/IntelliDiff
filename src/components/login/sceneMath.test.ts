import test from 'node:test';
import assert from 'node:assert/strict';
import {
  CRANE_FLIGHT_PERIOD_SEC,
  DISTANT_FLIGHT_PERIOD_SEC,
  SCENE_NATIVE_HEIGHT,
  SCENE_NATIVE_WIDTH,
  computeCoverTransform,
  evaluateBirdFlocks,
  evaluateClearGlassPixel,
  sceneUvToViewport,
  viewportToSceneUv,
} from './sceneMath';

test('object-cover coordinate transform preserves 0px round-trip parity across desktop, 4K, ultrawide, and mobile viewports', () => {
  const viewports: Array<[number, number]> = [
    [1366, 768],
    [1440, 900],
    [1920, 1080],
    [2560, 1440],
    [3840, 2160],
    [2560, 1080],
    [390, 844],
  ];

  for (const [vw, vh] of viewports) {
    const cover = computeCoverTransform(vw, vh, SCENE_NATIVE_WIDTH, SCENE_NATIVE_HEIGHT);
    assert.ok(cover.drawWidth >= vw - 1e-6, `drawWidth must cover ${vw}px`);
    assert.ok(cover.drawHeight >= vh - 1e-6, `drawHeight must cover ${vh}px`);
    assert.ok(cover.offsetX <= 1e-6, 'offsetX must be <= 0');
    assert.ok(cover.offsetY <= 1e-6, 'offsetY must be <= 0');

    // Center of viewport maps strictly to center of image (0.5, 0.5)
    const centerUv = viewportToSceneUv(vw * 0.5, vh * 0.5, cover);
    assert.ok(Math.abs(centerUv.u - 0.5) < 1e-9);
    assert.ok(Math.abs(centerUv.v - 0.5) < 1e-9);

    // Arbitrary card corner round-trip exactness
    const testPts: Array<[number, number]> = [
      [vw * 0.35, vh * 0.25],
      [vw * 0.65, vh * 0.78],
      [0, 0],
      [vw, vh],
    ];
    for (const [x, y] of testPts) {
      const uv = viewportToSceneUv(x, y, cover);
      const back = sceneUvToViewport(uv.u, uv.v, cover);
      assert.ok(Math.abs(back.x - x) < 1e-6);
      assert.ok(Math.abs(back.y - y) < 1e-6);
    }
  }
});

test('Clear Liquid Glass refraction enforces 0 distortion in center optical zone and smooth positive displacement in bevel', () => {
  const cardW = 448;
  const cardH = 480;
  const bevelPx = 28;
  const maxDisp = 11.5;

  // Interior center grid must have strictly ZERO displacement and ZERO chroma
  for (const [lx, ly] of [
    [cardW * 0.5, cardH * 0.5],
    [bevelPx + 1, bevelPx + 1],
    [cardW - bevelPx - 1, cardH - bevelPx - 1],
    [120, 200],
    [320, 340],
  ]) {
    const sample = evaluateClearGlassPixel(lx, ly, cardW, cardH, bevelPx, maxDisp);
    assert.equal(sample.bevelWeight, 0, `interior (${lx},${ly}) bevelWeight must be 0`);
    assert.equal(sample.dispX, 0, `interior (${lx},${ly}) dispX must be 0`);
    assert.equal(sample.dispY, 0, `interior (${lx},${ly}) dispY must be 0`);
    assert.equal(sample.chromaX, 0);
    assert.equal(sample.chromaY, 0);
  }

  // Outer bevel must produce non-zero, bounded, smoothly decaying displacement
  const nearLeftRim = evaluateClearGlassPixel(2, cardH * 0.5, cardW, cardH, bevelPx, maxDisp);
  const midLeftBevel = evaluateClearGlassPixel(14, cardH * 0.5, cardW, cardH, bevelPx, maxDisp);
  assert.ok(nearLeftRim.bevelWeight > midLeftBevel.bevelWeight);
  assert.ok(midLeftBevel.bevelWeight > 0);
  assert.ok(nearLeftRim.dispX > 0, 'left bevel bends rays inward (+x)');
  assert.ok(Math.abs(nearLeftRim.dispX) <= maxDisp + 1e-6);
  assert.ok(nearLeftRim.specular > midLeftBevel.specular);

  const nearRightRim = evaluateClearGlassPixel(cardW - 2, cardH * 0.5, cardW, cardH, bevelPx, maxDisp);
  assert.ok(nearRightRim.dispX < 0, 'right bevel bends rays inward (-x)');

  const nearTopRim = evaluateClearGlassPixel(cardW * 0.5, 2, cardW, cardH, bevelPx, maxDisp);
  assert.ok(nearTopRim.dispY > 0, 'top bevel bends rays inward (+y)');
  assert.ok(nearTopRim.specular > 0.3, 'top edge catches directional sunlight specular');
});

test('Bird flocks strictly fly right-to-left with seamless offscreen wrap and never intrude on top-left logo zone', () => {
  const dt = 0.5;
  const totalSec = Math.max(CRANE_FLIGHT_PERIOD_SEC, DISTANT_FLIGHT_PERIOD_SEC) * 1.5;

  let prev = evaluateBirdFlocks(0);
  assert.ok(prev.length >= 18, 'Must simulate both primary crane flock and distant bird flock');

  for (let t = dt; t <= totalSec; t += dt) {
    const curr = evaluateBirdFlocks(t);
    for (let i = 0; i < curr.length; i++) {
      const a = prev[i];
      const b = curr[i];
      assert.equal(a.id, b.id);

      const du = b.u - a.u;
      if (du > 0) {
        // Wrap-around MUST occur strictly offscreen (left exit < -0.08 -> right entry > 1.08)
        assert.ok(
          a.u < -0.05 && b.u > 1.05,
          `Bird ${b.id} wrapped visibly inside frame at t=${t}: ${a.u} -> ${b.u}`
        );
      } else {
        // Strictly moving right-to-left (negative horizontal velocity)
        assert.ok(du < 0, `Bird ${b.id} must strictly fly right-to-left at t=${t}`);
      }

      // Must never enter top-left RUI Logo band (u < 0.19, v < 0.16)
      if (b.u < 0.20) {
        assert.ok(b.v > 0.17, `Bird ${b.id} altitude v=${b.v} must stay clear of top-left Logo`);
      }

      // Wingbeat frame stays valid in [0, 16)
      assert.ok(b.wingFrame >= 0 && b.wingFrame < 16);
    }
    prev = curr;
  }
});

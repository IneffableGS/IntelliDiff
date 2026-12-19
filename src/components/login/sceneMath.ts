/**
 * Pure deterministic geometry, coordinate mapping, bird flock kinematics,
 * and Clear Liquid Glass edge-refraction math for the IntelliDiff login scene.
 *
 * Shared between the WebGL renderer, Canvas 2D fallback, and unit tests
 * so background projection and glass sampling maintain exact 0px parity
 * across all viewport sizes, aspect ratios, zoom levels, and DPR values.
 */

export const SCENE_NATIVE_WIDTH = 3840;
export const SCENE_NATIVE_HEIGHT = 2160;

export interface CoverTransform {
  /** Scale factor applied to native image dimensions to cover the viewport. */
  scale: number;
  /** Rendered width of the image in viewport CSS pixels. */
  drawWidth: number;
  /** Rendered height of the image in viewport CSS pixels. */
  drawHeight: number;
  /** Horizontal offset (<= 0) of the image origin in viewport CSS pixels. */
  offsetX: number;
  /** Vertical offset (<= 0) of the image origin in viewport CSS pixels. */
  offsetY: number;
}

/**
 * Computes exact CSS `object-cover` (`background-size: cover; background-position: center`)
 * projection parameters from native image dimensions to viewport dimensions.
 */
export function computeCoverTransform(
  viewportWidth: number,
  viewportHeight: number,
  imageWidth = SCENE_NATIVE_WIDTH,
  imageHeight = SCENE_NATIVE_HEIGHT
): CoverTransform {
  const vw = Math.max(1, viewportWidth);
  const vh = Math.max(1, viewportHeight);
  const iw = Math.max(1, imageWidth);
  const ih = Math.max(1, imageHeight);

  const scale = Math.max(vw / iw, vh / ih);
  const drawWidth = iw * scale;
  const drawHeight = ih * scale;
  const offsetX = (vw - drawWidth) * 0.5;
  const offsetY = (vh - drawHeight) * 0.5;

  return { scale, drawWidth, drawHeight, offsetX, offsetY };
}

/**
 * Maps a viewport CSS coordinate (x, y) to normalized wallpaper UV [0, 1] x [0, 1].
 * Note: v = 0 is top of image, v = 1 is bottom of image.
 */
export function viewportToSceneUv(
  x: number,
  y: number,
  cover: CoverTransform
): { u: number; v: number } {
  return {
    u: (x - cover.offsetX) / cover.drawWidth,
    v: (y - cover.offsetY) / cover.drawHeight,
  };
}

/**
 * Maps normalized wallpaper UV (u, v) back to viewport CSS pixels (x, y).
 */
export function sceneUvToViewport(
  u: number,
  v: number,
  cover: CoverTransform
): { x: number; y: number } {
  return {
    x: cover.offsetX + u * cover.drawWidth,
    y: cover.offsetY + v * cover.drawHeight,
  };
}

export interface ClearGlassSample {
  /** Signed distance inside the card from the nearest straight edge (px). */
  edgeDist: number;
  /** Normalized bevel factor in [0, 1]: 0 in the crystal-clear center, 1 at the outer rim. */
  bevelWeight: number;
  /** Outward optical refraction displacement in viewport CSS pixels. */
  dispX: number;
  dispY: number;
  /** Subtle RGB dispersion delta in viewport CSS pixels (zero in center). */
  chromaX: number;
  chromaY: number;
  /** Fresnel & directional rim specular intensity in [0, 1]. */
  specular: number;
}

/**
 * Evaluates physical plano-convex Clear Liquid Glass refraction for a sharp
 * 90-degree rectangular card (border-radius: 0).
 *
 * Invariants:
 *  - Center optical zone (edgeDist >= bevelPx) has strictly ZERO displacement
 *    and ZERO chromatic dispersion so the background stays razor-sharp.
 *  - Refraction concentrates cleanly in the edge bevel and decays smoothly (C2)
 *    toward the clear interior.
 */
export function evaluateClearGlassPixel(
  localX: number,
  localY: number,
  cardWidth: number,
  cardHeight: number,
  bevelPx = 28,
  maxDisplacementPx = 11.5
): ClearGlassSample {
  const distLeft = localX;
  const distRight = cardWidth - localX;
  const distTop = localY;
  const distBottom = cardHeight - localY;

  const edgeDist = Math.min(distLeft, distRight, distTop, distBottom);

  if (edgeDist >= bevelPx || edgeDist < 0) {
    return {
      edgeDist,
      bevelWeight: 0,
      dispX: 0,
      dispY: 0,
      chromaX: 0,
      chromaY: 0,
      specular: 0,
    };
  }

  // Smooth corner-blended outward normal from all four straight walls
  const wL = Math.max(0, 1 - distLeft / bevelPx);
  const wR = Math.max(0, 1 - distRight / bevelPx);
  const wT = Math.max(0, 1 - distTop / bevelPx);
  const wB = Math.max(0, 1 - distBottom / bevelPx);

  // Smoothstep weights so corner transitions are silky without diagonal creases
  const sL = wL * wL * (3 - 2 * wL);
  const sR = wR * wR * (3 - 2 * wR);
  const sT = wT * wT * (3 - 2 * wT);
  const sB = wB * wB * (3 - 2 * wB);

  let nx = sR - sL;
  let ny = sB - sT;
  const nLen = Math.hypot(nx, ny);
  if (nLen > 1e-5) {
    nx /= nLen;
    ny /= nLen;
  }

  // Combined smooth bevel strength (0 at inner edge of bevel, 1 at outer rim)
  const rawT = 1 - edgeDist / bevelPx;
  // Physical curved glass lens slope: gentle onset near interior, steeper refraction near rim
  const bevelWeight = Math.pow(rawT, 2.15);

  // Refractive bend pulls background rays inward along the lens thickness gradient
  const mag = bevelWeight * maxDisplacementPx;
  const dispX = -nx * mag;
  const dispY = -ny * mag;

  // Delicate optical chromatic edge dispersion (strictly outer 60% of bevel)
  const chromaT = Math.max(0, (rawT - 0.35) / 0.65);
  const chromaMag = chromaT * chromaT * 1.15;
  const chromaX = -nx * chromaMag;
  const chromaY = -ny * chromaMag;

  // Directional top-left sunlight + physical Fresnel rim sheen
  const lightDirX = -0.62;
  const lightDirY = -0.78;
  const directional = Math.max(0, nx * lightDirX + ny * lightDirY);
  const rimCrisp = Math.pow(rawT, 5.0);
  const rimSoft = Math.pow(rawT, 2.4);
  const specular = Math.min(1, rimCrisp * (0.48 + 0.52 * directional) + rimSoft * 0.16 * directional);

  return {
    edgeDist,
    bevelWeight,
    dispX,
    dispY,
    chromaX,
    chromaY,
    specular,
  };
}

export type BirdSpecies = 'crane' | 'distant';

export interface BirdBlueprint {
  id: number;
  species: BirdSpecies;
  /** Horizontal offset relative to flock leader (normalized UV, positive = trailing right). */
  offsetU: number;
  /** Base vertical altitude in normalized wallpaper coordinates [0, 1]. */
  baseV: number;
  /** Visual size scale relative to base sprite width. */
  scale: number;
  /** Depth transparency & atmospheric haze factor [0.45, 1.0]. */
  depthAlpha: number;
  /** Individual wingbeat frequency (cycles/sec). */
  flapHz: number;
  /** Individual wingbeat phase offset (radians). */
  phase: number;
  /** Vertical thermal bobbing amplitude (UV). */
  bobAmp: number;
  /** Vertical thermal bobbing frequency (rad/sec). */
  bobFreq: number;
  /** Fraction of glide cycle spent soaring with level wings [0.22, 0.45]. */
  glideRatio: number;
  /** Individual slight speed drift factor around flock speed [0.95, 1.05]. */
  speedJitter: number;
}

export interface BirdFrameState {
  id: number;
  species: BirdSpecies;
  /** Normalized wallpaper horizontal coordinate (can be slightly < 0 or > 1 offscreen). */
  u: number;
  /** Normalized wallpaper vertical coordinate. */
  v: number;
  /** Normalized sprite width in wallpaper U units. */
  widthU: number;
  /** Normalized sprite height in wallpaper V units. */
  heightV: number;
  /** Continuous wingbeat frame index in [0, 15.999]. */
  wingFrame: number;
  /** Subtle pitch/bank tilt angle in radians. */
  tiltRad: number;
  /** Depth-adjusted opacity. */
  alpha: number;
}

/**
 * Primary flock of 11 Oriental white cranes modeled directly on the composition,
 * staggered echelon formation, and perspective proportions of RUI_wallpaper.jpg.
 *
 * Altitude band v ∈ [0.195, 0.345]:
 *  - Safely below the top-left RUI Logo (v ∈ [0.07, 0.145]).
 *  - Glides smoothly across the upper sky & across the upper portion of the
 *    Clear Liquid Glass login card so edge refraction is vividly observable.
 */
export const PRIMARY_CRANE_FLOCK: readonly BirdBlueprint[] = [
  // Lead echelon (leftmost, slightly smaller distant perspective)
  { id: 0, species: 'crane', offsetU: 0.00, baseV: 0.312, scale: 0.62, depthAlpha: 0.86, flapHz: 1.55, phase: 0.2, bobAmp: 0.0035, bobFreq: 0.42, glideRatio: 0.34, speedJitter: 1.015 },
  { id: 1, species: 'crane', offsetU: 0.032, baseV: 0.326, scale: 0.68, depthAlpha: 0.89, flapHz: 1.48, phase: 1.4, bobAmp: 0.0040, bobFreq: 0.38, glideRatio: 0.30, speedJitter: 1.008 },
  { id: 2, species: 'crane', offsetU: 0.068, baseV: 0.304, scale: 0.72, depthAlpha: 0.91, flapHz: 1.42, phase: 2.6, bobAmp: 0.0038, bobFreq: 0.46, glideRatio: 0.36, speedJitter: 1.002 },
  // Mid flock (graceful staggered ribbon)
  { id: 3, species: 'crane', offsetU: 0.098, baseV: 0.322, scale: 0.76, depthAlpha: 0.93, flapHz: 1.38, phase: 3.9, bobAmp: 0.0042, bobFreq: 0.35, glideRatio: 0.32, speedJitter: 0.998 },
  { id: 4, species: 'crane', offsetU: 0.114, baseV: 0.292, scale: 0.78, depthAlpha: 0.94, flapHz: 1.36, phase: 0.9, bobAmp: 0.0045, bobFreq: 0.40, glideRatio: 0.38, speedJitter: 1.004 },
  { id: 5, species: 'crane', offsetU: 0.145, baseV: 0.314, scale: 0.86, depthAlpha: 0.96, flapHz: 1.30, phase: 2.1, bobAmp: 0.0048, bobFreq: 0.33, glideRatio: 0.35, speedJitter: 0.996 },
  { id: 6, species: 'crane', offsetU: 0.172, baseV: 0.302, scale: 0.84, depthAlpha: 0.95, flapHz: 1.34, phase: 4.5, bobAmp: 0.0044, bobFreq: 0.37, glideRatio: 0.31, speedJitter: 1.000 },
  // Closer trailing cranes (larger wingspan, slower serene strokes)
  { id: 7, species: 'crane', offsetU: 0.205, baseV: 0.328, scale: 0.90, depthAlpha: 0.97, flapHz: 1.24, phase: 5.2, bobAmp: 0.0050, bobFreq: 0.31, glideRatio: 0.40, speedJitter: 0.992 },
  { id: 8, species: 'crane', offsetU: 0.228, baseV: 0.286, scale: 1.05, depthAlpha: 0.98, flapHz: 1.18, phase: 1.8, bobAmp: 0.0054, bobFreq: 0.29, glideRatio: 0.38, speedJitter: 0.994 },
  { id: 9, species: 'crane', offsetU: 0.268, baseV: 0.310, scale: 0.78, depthAlpha: 0.88, flapHz: 1.32, phase: 3.3, bobAmp: 0.0040, bobFreq: 0.36, glideRatio: 0.34, speedJitter: 0.988 },
  // Iconic high soaring crane (matching the majestic rightmost crane in RUI_wallpaper.jpg)
  { id: 10, species: 'crane', offsetU: 0.318, baseV: 0.224, scale: 1.22, depthAlpha: 0.99, flapHz: 1.08, phase: 0.5, bobAmp: 0.0058, bobFreq: 0.26, glideRatio: 0.42, speedJitter: 0.986 },
];

/**
 * Distant valley flock of 9 tiny muted ink-indigo silhouettes gliding slowly
 * across the misty mid-valley corridor (v ∈ [0.535, 0.588]) below the slogan.
 */
export const DISTANT_BIRD_FLOCK: readonly BirdBlueprint[] = [
  { id: 100, species: 'distant', offsetU: 0.000, baseV: 0.556, scale: 0.74, depthAlpha: 0.62, flapHz: 2.15, phase: 0.4, bobAmp: 0.0022, bobFreq: 0.55, glideRatio: 0.25, speedJitter: 1.01 },
  { id: 101, species: 'distant', offsetU: 0.018, baseV: 0.562, scale: 0.82, depthAlpha: 0.66, flapHz: 2.05, phase: 1.9, bobAmp: 0.0020, bobFreq: 0.48, glideRatio: 0.28, speedJitter: 1.00 },
  { id: 102, species: 'distant', offsetU: 0.031, baseV: 0.550, scale: 0.78, depthAlpha: 0.64, flapHz: 2.10, phase: 3.1, bobAmp: 0.0024, bobFreq: 0.52, glideRatio: 0.26, speedJitter: 1.005 },
  { id: 103, species: 'distant', offsetU: 0.046, baseV: 0.578, scale: 0.86, depthAlpha: 0.68, flapHz: 1.95, phase: 4.4, bobAmp: 0.0021, bobFreq: 0.44, glideRatio: 0.30, speedJitter: 0.995 },
  { id: 104, species: 'distant', offsetU: 0.058, baseV: 0.568, scale: 0.90, depthAlpha: 0.70, flapHz: 1.90, phase: 5.5, bobAmp: 0.0025, bobFreq: 0.47, glideRatio: 0.28, speedJitter: 0.998 },
  { id: 105, species: 'distant', offsetU: 0.072, baseV: 0.554, scale: 0.76, depthAlpha: 0.60, flapHz: 2.20, phase: 0.9, bobAmp: 0.0018, bobFreq: 0.58, glideRatio: 0.24, speedJitter: 1.004 },
  { id: 106, species: 'distant', offsetU: 0.088, baseV: 0.544, scale: 0.84, depthAlpha: 0.65, flapHz: 2.00, phase: 2.4, bobAmp: 0.0022, bobFreq: 0.50, glideRatio: 0.27, speedJitter: 0.992 },
  { id: 107, species: 'distant', offsetU: 0.102, baseV: 0.562, scale: 0.72, depthAlpha: 0.58, flapHz: 2.25, phase: 3.8, bobAmp: 0.0019, bobFreq: 0.53, glideRatio: 0.25, speedJitter: 0.996 },
  { id: 108, species: 'distant', offsetU: 0.118, baseV: 0.548, scale: 0.80, depthAlpha: 0.63, flapHz: 2.08, phase: 5.0, bobAmp: 0.0021, bobFreq: 0.49, glideRatio: 0.29, speedJitter: 0.990 },
];

export const CRANE_FLIGHT_PERIOD_SEC = 44.0;
export const DISTANT_FLIGHT_PERIOD_SEC = 64.0;

/**
 * Computes continuous, strictly right-to-left bird positions & flap-glide states at time `tSec`.
 *
 * Wrapping span covers u ∈ [-0.14, 1.46] (span = 1.60) so the entire flock clears
 * the left edge completely offscreen before seamlessly re-entering from offscreen right —
 * zero visible pop-in, zero abrupt reset, strictly negative du/dt.
 */
export function evaluateBirdFlocks(tSec: number): BirdFrameState[] {
  const out: BirdFrameState[] = [];

  // Primary crane flock: start near original composition (leader u ≈ 0.65 at t = 0)
  // so cranes are immediately recognizable & glide smoothly leftward across the glass card!
  const craneSpan = 1.62;
  const craneSpeed = craneSpan / CRANE_FLIGHT_PERIOD_SEC; // ~0.0368 UV/sec (~141px/sec at 4K 3840px)
  const craneStartU = 0.64;

  for (const b of PRIMARY_CRANE_FLOCK) {
    // Strictly monotonic right-to-left displacement with seamless offscreen wrap
    const rawPos = craneStartU + b.offsetU - tSec * craneSpeed * b.speedJitter;
    // Wrap into [-0.16, 1.46)
    const wrappedU = ((((rawPos + 0.16) % craneSpan) + craneSpan) % craneSpan) - 0.16;

    // Gentle organic formation altitude undulation (no jarring vertical motion)
    const cycleCount = Math.floor((craneStartU + b.offsetU - rawPos) / craneSpan);
    const cycleAltShift = Math.sin(cycleCount * 1.7 + b.id * 0.9) * 0.012;
    const v =
      b.baseV +
      cycleAltShift +
      Math.sin(tSec * b.bobFreq + b.phase) * b.bobAmp +
      Math.cos(tSec * b.bobFreq * 0.53 + b.id) * (b.bobAmp * 0.45);

    // Natural flap-then-glide wing kinematics:
    // Smooth periodic envelope alternates 3-4 wingbeats with a serene outstretched glide (frame ~7.5)
    const glideCycle = (tSec * 0.19 + b.phase * 0.17) % 1.0;
    const isGliding = glideCycle > 1.0 - b.glideRatio;
    let wingFrame: number;
    if (isGliding) {
      // Smoothly hold level/slight-dihedral soaring wings with tiny air-current tremor
      const gT = (glideCycle - (1.0 - b.glideRatio)) / b.glideRatio;
      wingFrame = 7.5 + Math.sin(gT * Math.PI) * 0.9;
    } else {
      const flapPhase = (tSec * b.flapHz + b.phase / (Math.PI * 2)) % 1.0;
      wingFrame = ((flapPhase * 16.0) % 16.0 + 16.0) % 16.0;
    }

    // Subtle flight pitch/banking following vertical velocity
    const dv = Math.cos(tSec * b.bobFreq + b.phase) * b.bobAmp * b.bobFreq;
    const tiltRad = Math.max(-0.14, Math.min(0.14, dv * 12.0));

    // Base crane dimensions in wallpaper UV space (3840x2160 4K aspect 16:9)
    const widthU = 0.037 * b.scale;
    const heightV = widthU * (SCENE_NATIVE_WIDTH / SCENE_NATIVE_HEIGHT) * 0.86;

    // Smooth edge fade only far offscreen (u < -0.08 or u > 1.12)
    out.push({
      id: b.id,
      species: 'crane',
      u: wrappedU,
      v,
      widthU,
      heightV,
      wingFrame,
      tiltRad,
      alpha: b.depthAlpha,
    });
  }

  // Distant small flock: starts near original composition (u ≈ 0.54 at t = 0), glides slowly right-to-left
  const distantSpan = 1.48;
  const distantSpeed = distantSpan / DISTANT_FLIGHT_PERIOD_SEC;
  const distantStartU = 0.53;

  for (const b of DISTANT_BIRD_FLOCK) {
    const rawPos = distantStartU + b.offsetU - tSec * distantSpeed * b.speedJitter;
    const wrappedU = ((((rawPos + 0.12) % distantSpan) + distantSpan) % distantSpan) - 0.12;

    const v =
      b.baseV +
      Math.sin(tSec * b.bobFreq + b.phase) * b.bobAmp;

    const flapPhase = (tSec * b.flapHz + b.phase / (Math.PI * 2)) % 1.0;
    const wingFrame = ((flapPhase * 16.0) % 16.0 + 16.0) % 16.0;

    const widthU = 0.0115 * b.scale;
    const heightV = widthU * (SCENE_NATIVE_WIDTH / SCENE_NATIVE_HEIGHT) * 0.72;

    out.push({
      id: b.id,
      species: 'distant',
      u: wrappedU,
      v,
      widthU,
      heightV,
      wingFrame,
      tiltRad: 0,
      alpha: b.depthAlpha,
    });
  }

  return out;
}

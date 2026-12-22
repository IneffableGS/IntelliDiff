/**
 * Unified real-time dynamic Oriental landscape + Clear Liquid Glass optical
 * refraction engine for the IntelliDiff login page.
 *
 * Architecture:
 *  - Primary backend: Hardware-accelerated WebGL two-pass pipeline:
 *      Pass 1 (up to 3840x2160 4K offscreen FBO): Live animated sky clouds (dual-phase
 *        advection + soft FBM), 3-layer depth-occluded mountain mist,
 *        perspective-scaled lake water ripples strictly inside the water mask,
 *        subtle natural breathing radiance, and live right-to-left flying
 *        crane + distant bird flocks — with pixel-exact Logo & Calligraphy
 *        brand protection.
 *      Pass 2 (full-viewport screen pass): Exact `object-cover` projection of
 *        the live Pass 1 scene texture + real-time Clear Liquid Glass optical
 *        refraction inside the sharp right-angle login card rect (crystal-clear
 *        0-blur interior transmission, plano-convex edge refraction with
 *        bilinear sampling, subtle chromatic edge dispersion, and physical
 *        Fresnel specular rim).
 *  - Automatic fallback backend: Canvas 2D renderer sharing the exact same
 *    coordinate transform, bird kinematics, and precomputed bevel LUT for
 *    real pixel-displacement refraction when WebGL is unavailable or lost.
 *  - Static-clear safe fallback: If assets fail to load, yields cleanly to
 *    CSS static original wallpaper + transparent right-angle glass border so
 *    authentication is never interrupted.
 */

import {
  BirdFrameState,
  CoverTransform,
  SCENE_NATIVE_HEIGHT,
  SCENE_NATIVE_WIDTH,
  computeCoverTransform,
  evaluateBirdFlocks,
  evaluateClearGlassPixel,
} from './sceneMath';
import {
  SPRITE_CELL_H,
  SPRITE_CELL_W,
  SPRITE_COLS,
  SPRITE_ROWS,
  createBirdSpriteAtlas,
} from './craneSprites';

export type LoginRenderMode = 'webgl' | 'canvas2d' | 'static-clear';

export interface CardRectCss {
  left: number;
  top: number;
  width: number;
  height: number;
  opacity: number;
}

export interface LoginSceneDiagnostics {
  mode: LoginRenderMode;
  running: boolean;
  reducedMotion: boolean;
  frameCount: number;
  simTimeSec: number;
  avgFrameMs: number;
  effectiveFps: number;
  dpr: number;
  viewport: { width: number; height: number };
  sceneResolution: { width: number; height: number };
  canvasResolution: { width: number; height: number };
  cover: CoverTransform;
  cardRect: CardRectCss;
  bevelPx: number;
  refractionStrengthPx: number;
  birds: Array<{ id: number; species: string; u: number; v: number }>;
  webglVersion: 0 | 1 | 2;
  loadedAssets: { bg: string; masks: string; brandMask: string };
  webglContextLostCount: number;
}

export interface RendererOptions {
  canvas: HTMLCanvasElement;
  getCardRect: () => CardRectCss | null;
  reducedMotion: boolean;
  forceMode?: 'webgl' | 'canvas2d';
  onModeChange?: (mode: LoginRenderMode) => void;
}

const ASSET_CLEAN_BG_CANDIDATES = [
  '/assets/RUI_wallpaper_clean_4k.webp',
  '/assets/RUI_wallpaper_4k.webp',
  '/assets/RUI_wallpaper_4k.jpg',
  '/assets/RUI_wallpaper_clean.jpg',
];
const ASSET_MASKS_CANDIDATES = [
  '/assets/RUI_wallpaper_masks_4k.webp',
  '/assets/RUI_wallpaper_masks_4k.png',
  '/assets/RUI_wallpaper_masks_4k.jpg',
  '/assets/RUI_wallpaper_masks.png',
];
const ASSET_BRAND_MASK_CANDIDATES = [
  '/assets/RUI_wallpaper_brand_mask_4k.webp',
  '/assets/RUI_wallpaper_brand_mask_4k.png',
  '/assets/RUI_wallpaper_brand_mask.png',
];

// ============================================================================
// WebGL Shaders
// ============================================================================

const FULLSCREEN_VS = `
attribute vec2 aPos;
varying vec2 vUv;
void main() {
  vUv = vec2(aPos.x * 0.5 + 0.5, 0.5 - aPos.y * 0.5);
  gl_Position = vec4(aPos, 0.0, 1.0);
}
`;

/**
 * Pass 1 Fragment Shader: Live Dynamic Oriental Shan-Shui Scene
 * Renders to up to 3840x2160 (4K UHD) offscreen FBO in exact native wallpaper coordinates.
 */
const SCENE_FS = `
precision highp float;

varying vec2 vUv;

uniform sampler2D uCleanBg;
uniform sampler2D uMasks;
uniform sampler2D uBrandMask;
uniform float uTime;

// Smooth value noise & FBM (tile-free, artifact-free)
float hash21(vec2 p) {
  p = fract(p * vec2(123.34, 456.21));
  p += dot(p, p + 45.32);
  return fract(p.x * p.y);
}

float vnoise(vec2 p) {
  vec2 i = floor(p);
  vec2 f = fract(p);
  vec2 u = f * f * (3.0 - 2.0 * f);
  float a = hash21(i);
  float b = hash21(i + vec2(1.0, 0.0));
  float c = hash21(i + vec2(0.0, 1.0));
  float d = hash21(i + vec2(1.0, 1.0));
  return mix(mix(a, b, u.x), mix(c, d, u.x), u.y);
}

float fbm(vec2 p) {
  float v = 0.0;
  float amp = 0.52;
  mat2 rot = mat2(0.82, 0.57, -0.57, 0.82);
  for (int i = 0; i < 5; i++) {
    v += amp * vnoise(p);
    p = rot * p * 2.03 + vec2(17.1, 9.7);
    amp *= 0.5;
  }
  return v;
}

void main() {
  vec2 uv = vUv;
  vec3 mask = texture2D(uMasks, uv).rgb;
  float skyMask = smoothstep(0.015, 0.985, mask.r);
  float mistMask = smoothstep(0.015, 0.985, mask.g);
  float waterMask = smoothstep(0.015, 0.985, mask.b);
  float brandMask = texture2D(uBrandMask, uv).r;

  vec3 origColor = texture2D(uCleanBg, uv).rgb;
  vec3 color = origColor;

  // --------------------------------------------------------------------------
  // 1. Sky Clouds: Slow natural dual-phase flow advection + subtle wisps
  //    Period ~88s, zero seams, zero whole-sky stretching, brand excluded.
  // --------------------------------------------------------------------------
  if (skyMask > 0.005) {
    float cycle = uTime / 88.0;
    float p0 = fract(cycle);
    float p1 = fract(cycle + 0.5);
    float blend = abs(2.0 * p0 - 1.0);

    // Subtle spatial modulation so clouds drift organically rather than sliding uniformly
    float flowNoise = fbm(vec2(uv.x * 3.8 + uTime * 0.004, uv.y * 5.2));
    vec2 flowDir = vec2(0.0155, -0.0018) * (0.65 + 0.70 * flowNoise);

    vec2 uv0 = clamp(uv + flowDir * (p0 - 0.5) * skyMask, vec2(0.002), vec2(0.998));
    vec2 uv1 = clamp(uv + flowDir * (p1 - 0.5) * skyMask, vec2(0.002), vec2(0.998));

    // Guard against sampling across brand mask or mountain boundaries
    float guard0 = 1.0 - texture2D(uBrandMask, uv0).r;
    float guard1 = 1.0 - texture2D(uBrandMask, uv1).r;
    vec3 c0 = mix(origColor, texture2D(uCleanBg, uv0).rgb, guard0);
    vec3 c1 = mix(origColor, texture2D(uCleanBg, uv1).rgb, guard1);
    vec3 advectedSky = mix(c0, c1, blend);

    // Two-depth translucent cloud wisps (high cirrus & mid cumulus drift)
    float wispHigh = fbm(vec2(uv.x * 5.2 + uTime * 0.0062, uv.y * 8.4 - uTime * 0.0012));
    float wispMid  = fbm(vec2(uv.x * 3.4 + uTime * 0.0105 + wispHigh * 0.45, uv.y * 6.0));
    float cloudWisp = smoothstep(0.50, 0.84, wispMid) * 0.095 + smoothstep(0.56, 0.88, wispHigh) * 0.055;

    // Preserve azure sky saturation while giving clouds airy depth
    vec3 cloudTint = vec3(0.975, 0.990, 1.0);
    color = mix(color, advectedSky, skyMask * 0.88);
    color = mix(color, cloudTint, cloudWisp * skyMask);
  }

  // --------------------------------------------------------------------------
  // 2. Mountain Mist: 3 depth layers (far ~46s, mid ~32s, foreground ~22s)
  //    Constrained by G depth/occlusion mask so mountain cores & foreground
  //    pines occlude the mist naturally.
  // --------------------------------------------------------------------------
  if (mistMask > 0.005) {
    // Vertical bands for depth stratification
    float farBand  = smoothstep(0.38, 0.50, uv.y) * (1.0 - smoothstep(0.64, 0.74, uv.y));
    float midBand  = smoothstep(0.50, 0.62, uv.y) * (1.0 - smoothstep(0.73, 0.79, uv.y));
    float foreBand = smoothstep(0.68, 0.75, uv.y) * (1.0 - smoothstep(0.775, 0.795, uv.y));

    // Domain-warped wispy ink-wash mist patterns
    float warp = fbm(vec2(uv.x * 3.2 + uTime * 0.009, uv.y * 7.5));
    float nFar  = fbm(vec2(uv.x * 3.6 + uTime * 0.0115 + warp * 0.35, uv.y * 9.0));
    float nMid  = fbm(vec2(uv.x * 4.8 - uTime * 0.0158 + warp * 0.55, uv.y * 11.5 + sin(uTime * 0.14 + uv.x * 5.0) * 0.08));
    float nFore = fbm(vec2(uv.x * 6.4 + uTime * 0.0215, uv.y * 15.0 + warp * 0.40));

    float farMist  = smoothstep(0.42, 0.80, nFar)  * farBand  * 0.16;
    float midMist  = smoothstep(0.40, 0.78, nMid)  * midBand  * 0.21;
    float foreMist = smoothstep(0.38, 0.76, nFore) * foreBand * 0.24;

    float totalMist = clamp((farMist + midMist + foreMist) * mistMask, 0.0, 0.34);

    // Harmonize mist tint with original warm-ivory/ice-blue valley haze
    vec3 mistColor = mix(vec3(0.945, 0.972, 0.998), vec3(0.985, 0.992, 1.0), foreBand);
    color = mix(color, mistColor, totalMist);
  }

  // --------------------------------------------------------------------------
  // 3. Lake Water & Reflections: Perspective-scaled multi-wave ripples
  //    Strictly inside B mask (0 leakage onto shoreline, rocks, or mountains).
  // --------------------------------------------------------------------------
  if (waterMask > 0.005) {
    float depth = clamp((uv.y - 0.785) / 0.215, 0.0, 1.0);
    // Perspective wave frequency: finer near horizon, broader toward bottom
    float perspY = mix(115.0, 38.0, sqrt(depth));
    float perspX = mix(24.0, 9.5, depth);

    // 4 incommensurate wave components (periods ~8.5s to 14.5s) + fine 4K capillary shimmer
    float w1 = sin(uv.y * perspY + uv.x * perspX + uTime * 0.72);
    float w2 = sin(uv.y * (perspY * 1.42) - uv.x * (perspX * 1.35) - uTime * 0.56 + 1.4);
    float w3 = cos(uv.y * (perspY * 0.68) + uv.x * (perspX * 0.72) + uTime * 0.44 + 2.7);
    float w4 = sin(uv.y * (perspY * 2.15) + uv.x * (perspX * 1.90) - uTime * 0.88 + 0.6);
    float w5 = sin(uv.y * (perspY * 3.40) - uv.x * (perspX * 2.60) + uTime * 1.12 + 2.1);

    float waveH = w1 * 0.40 + w2 * 0.28 + w3 * 0.17 + w4 * 0.10 + w5 * 0.05;
    float waveV = cos(uv.y * (perspY * 0.95) - uv.x * (perspX * 0.60) + uTime * 0.52) * 0.65
                + sin(uv.y * (perspY * 1.60) + uTime * 0.67) * 0.35;

    float ampH = mix(0.00045, 0.0038, depth) * waterMask;
    float ampV = mix(0.00018, 0.00145, depth) * waterMask;

    vec2 waterUv = uv + vec2(waveH * ampH, waveV * ampV);
    // Ensure vertical ripple never samples above the shoreline into non-water land
    float sampleWaterMask = texture2D(uMasks, clamp(waterUv, vec2(0.001), vec2(0.999))).b;
    waterUv = mix(uv, clamp(waterUv, vec2(0.001), vec2(0.999)), sampleWaterMask);

    vec3 rippledLake = texture2D(uCleanBg, waterUv).rgb;

    // Gentle sky specular reflection sheen on ripple crests
    float crest = smoothstep(0.32, 0.95, waveH * 0.65 + waveV * 0.35);
    float glint = crest * mix(0.015, 0.042, depth) * waterMask;
    rippledLake = mix(rippledLake, vec3(0.96, 0.985, 1.0), glint);

    color = mix(color, rippledLake, waterMask);
  }

  // --------------------------------------------------------------------------
  // 4. Restrained Natural Breathing Sunlight (±2.0% gentle local radiance)
  //    Period ~38s, zero flashing, zero color-temperature shift.
  // --------------------------------------------------------------------------
  float breath = sin(uTime * 0.165) * 0.5 + sin(uTime * 0.105 + 1.3) * 0.5;
  float lum = dot(color, vec3(0.299, 0.587, 0.114));
  float lightRegion = (skyMask * 0.55 + waterMask * 0.45 + smoothstep(0.62, 0.92, lum) * 0.35) * (1.0 - brandMask);
  color *= (1.0 + breath * 0.020 * lightRegion);

  // --------------------------------------------------------------------------
  // 5. Protected Brand Anchor Lock (Logo + "瑞泽一生 众享美好")
  //    Untouched original pixels guarantee zero drift, zero warp, zero blur.
  // --------------------------------------------------------------------------
  color = mix(color, origColor, brandMask);

  gl_FragColor = vec4(clamp(color, 0.0, 1.0), 1.0);
}
`;

/**
 * Bird Sprite Batch Shader (drawn onto Pass 1 sceneFBO so birds are baked into
 * the live scene texture BEFORE Pass 2 Clear Liquid Glass refraction!).
 */
const BIRD_VS = `
attribute vec2 aPos;     // Normalized wallpaper UV (0..1, 0..1)
attribute vec2 aTexUv;   // Atlas UV
attribute float aAlpha;

varying vec2 vTexUv;
varying vec2 vSceneUv;
varying float vAlpha;

void main() {
  vTexUv = aTexUv;
  vSceneUv = aPos;
  vAlpha = aAlpha;
  vec2 clip = vec2(aPos.x * 2.0 - 1.0, 1.0 - aPos.y * 2.0);
  gl_Position = vec4(clip, 0.0, 1.0);
}
`;

const BIRD_FS = `
precision highp float;

varying vec2 vTexUv;
varying vec2 vSceneUv;
varying float vAlpha;

uniform sampler2D uBirdAtlas;
uniform sampler2D uBrandMask;

void main() {
  vec4 tex = texture2D(uBirdAtlas, vTexUv);
  if (tex.a < 0.01) discard;
  // Softly yield behind protected brand Logo & Calligraphy strokes
  float brandProt = texture2D(uBrandMask, clamp(vSceneUv, 0.0, 1.0)).r;
  float alpha = tex.a * vAlpha * (1.0 - brandProt * 0.92);
  if (alpha < 0.01) discard;
  gl_FragColor = vec4(tex.rgb, alpha);
}
`;

/**
 * Pass 2 Fragment Shader: Exact Viewport Cover Projection + Clear Liquid Glass
 * Real-Time Optical Refraction.
 *
 * Key physical guarantees:
 *  - Zero blur anywhere in the central optical zone (1:1 live scene sampling).
 *  - Smooth C2 plano-convex edge refraction strictly within the outer bevel.
 *  - Subtle optical chromatic dispersion strictly in outer bevel rim.
 *  - Crisp 90-degree rectangular silhouette (border-radius: 0) with physical
 *    top-left specular Fresnel highlight and cool translucent crystal rim.
 */
const COMPOSITE_GLASS_FS = `
precision highp float;

varying vec2 vUv;

uniform sampler2D uSceneTex;
uniform vec2 uViewport;      // CSS viewport width, height
uniform vec4 uCoverRect;     // offsetX, offsetY, drawWidth, drawHeight (CSS px)
uniform vec4 uCardRect;      // left, top, width, height (CSS px)
uniform float uCardAlpha;    // 0..1 (tracks smooth FadeUp entrance)
uniform float uBevelPx;      // Edge optical bevel width (CSS px)
uniform float uRefractPx;    // Max edge refraction displacement (CSS px)

vec2 cssToSceneUv(vec2 cssPos) {
  vec2 uv = clamp((cssPos - uCoverRect.xy) / uCoverRect.zw, vec2(0.001), vec2(0.999));
  // Pass 1 renders image-top (vUv.y = 0) at clip y = +1 (FBO texture v = 1),
  // so invert Y here to match viewport top-down coordinates 1:1.
  return vec2(uv.x, 1.0 - uv.y);
}

void main() {
  vec2 cssPos = vUv * uViewport;
  vec2 baseUv = cssToSceneUv(cssPos);
  vec3 bgColor = texture2D(uSceneTex, baseUv).rgb;

  // Outside card or card hidden -> pure sharp animated landscape
  if (uCardRect.z <= 2.0 || uCardRect.w <= 2.0 || uCardAlpha <= 0.005) {
    gl_FragColor = vec4(bgColor, 1.0);
    return;
  }

  vec2 local = cssPos - uCardRect.xy;
  vec2 size = uCardRect.zw;

  bool inside = local.x >= 0.0 && local.x <= size.x && local.y >= 0.0 && local.y <= size.y;

  if (!inside) {
    // Ultra-restrained grounded ambient contact shadow right outside the 90-degree card rim
    vec2 outsideDelta = max(vec2(0.0), max(-local, local - size));
    float outDist = length(outsideDelta);
    float contactShadow = exp(-outDist * 0.14) * 0.075 * uCardAlpha;
    float softShadow = exp(-outDist * 0.045) * 0.045 * uCardAlpha;
    vec3 outCol = mix(bgColor, vec3(0.05, 0.10, 0.22), contactShadow + softShadow);
    gl_FragColor = vec4(outCol, 1.0);
    return;
  }

  // Exact straight-wall distances inside the sharp 90-degree rectangle
  float dL = local.x;
  float dR = size.x - local.x;
  float dT = local.y;
  float dB = size.y - local.y;
  float edgeDist = min(min(dL, dR), min(dT, dB));

  float bevel = max(8.0, min(uBevelPx, min(size.x, size.y) * 0.12));

  // Smooth corner-blended outward normal (zero diagonal crease)
  float wL = clamp(1.0 - dL / bevel, 0.0, 1.0);
  float wR = clamp(1.0 - dR / bevel, 0.0, 1.0);
  float wT = clamp(1.0 - dT / bevel, 0.0, 1.0);
  float wB = clamp(1.0 - dB / bevel, 0.0, 1.0);
  float sL = wL * wL * (3.0 - 2.0 * wL);
  float sR = wR * wR * (3.0 - 2.0 * wR);
  float sT = wT * wT * (3.0 - 2.0 * wT);
  float sB = wB * wB * (3.0 - 2.0 * wB);

  vec2 n = vec2(sR - sL, sB - sT);
  float nLen = length(n);
  if (nLen > 0.0001) {
    n /= nLen;
  }

  // Bevel lens profile: strictly 0.0 in the entire crystal-clear interior (edgeDist >= bevel)
  float rawT = clamp(1.0 - edgeDist / bevel, 0.0, 1.0);
  float bevelWeight = pow(rawT, 2.15);

  // Real-time optical refraction sampling of the live dynamic scene texture
  vec2 dispCss = -n * (bevelWeight * uRefractPx);
  vec2 refractCss = cssPos + dispCss;

  // Delicate optical chromatic dispersion strictly in outer bevel rim
  float chromaT = clamp((rawT - 0.35) / 0.65, 0.0, 1.0);
  vec2 chromaCss = -n * (chromaT * chromaT * 1.20);

  vec3 glassSample;
  if (chromaT > 0.001) {
    float rCh = texture2D(uSceneTex, cssToSceneUv(refractCss + chromaCss)).r;
    float gCh = texture2D(uSceneTex, cssToSceneUv(refractCss)).g;
    float bCh = texture2D(uSceneTex, cssToSceneUv(refractCss - chromaCss)).b;
    glassSample = vec3(rCh, gCh, bCh);
  } else {
    // 100% pure crystal-clear 1:1 bilinear sample — ZERO blur, ZERO distortion!
    glassSample = texture2D(uSceneTex, cssToSceneUv(refractCss)).rgb;
  }

  // Subtle high-transparency optical glass transmission tint (NO milky veil, NO frosted blur)
  // Ultra-clear optical crystal glaze (~5.5% center lift, gently rising at grazing bevel)
  vec2 uvCard = local / size;
  float diagSheen = smoothstep(0.0, 0.85, 1.0 - (uvCard.x * 0.55 + uvCard.y * 0.45)) * 0.032;
  float centerGlaze = 0.055 + diagSheen;
  float bevelGlaze = bevelWeight * 0.11;
  vec3 glassColor = mix(glassSample, vec3(0.980, 0.992, 1.0), centerGlaze + bevelGlaze);

  // Subtle optical internal bevel caustic band (gives thick crystal-glass depth along edges)
  float causticBand = exp(-pow((edgeDist - bevel * 0.32) / max(3.5, bevel * 0.16), 2.0));
  float lightAlign = max(0.0, dot(n, normalize(vec2(-0.62, -0.78))));
  glassColor = mix(glassColor, vec3(0.99, 0.996, 1.0), causticBand * (0.07 + 0.10 * lightAlign));

  // Physical Fresnel rim specular (crisp 1.5px bright top/left crystal edge, cool bottom/right rim)
  float outerRim = smoothstep(2.2, 0.0, edgeDist);
  float innerHairline = smoothstep(1.6, 0.0, abs(edgeDist - 1.6));
  float topLeftRim = max(smoothstep(1.6, 0.0, dT), smoothstep(1.6, 0.0, dL));
  float bottomRightRim = max(smoothstep(1.4, 0.0, dB), smoothstep(1.4, 0.0, dR));

  // Luminous white specular edge on top/left
  glassColor = mix(glassColor, vec3(1.0, 1.0, 1.0), topLeftRim * 0.72);
  // Subtle cool crystal reflection on bottom/right
  glassColor = mix(glassColor, vec3(0.84, 0.92, 1.0), bottomRightRim * 0.38);
  // Crisp outer precision edge definition
  glassColor = mix(glassColor, vec3(0.145, 0.388, 0.922), outerRim * 0.12);
  glassColor = mix(glassColor, vec3(1.0, 1.0, 1.0), innerHairline * 0.16 * (0.4 + 0.6 * lightAlign));

  vec3 finalColor = mix(bgColor, glassColor, uCardAlpha);

  // Interleaved Gradient Noise (IGN) dithering (±0.5/255) eliminates 8-bit sky/mist banding
  float ign = fract(52.9829189 * fract(dot(gl_FragCoord.xy, vec2(0.06711056, 0.00583715))));
  finalColor += (ign - 0.5) / 255.0;

  gl_FragColor = vec4(clamp(finalColor, 0.0, 1.0), 1.0);
}
`;

// ============================================================================
// Helper: Load local image asset safely
// ============================================================================

function loadImage(src: string): Promise<HTMLImageElement> {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.decoding = 'async';
    img.onload = () => resolve(img);
    img.onerror = () => reject(new Error(`Failed to load ${src}`));
    img.src = src;
  });
}

async function loadFirstAvailableImage(
  candidates: readonly string[]
): Promise<{ img: HTMLImageElement; src: string }> {
  let lastErr: unknown = null;
  for (const src of candidates) {
    try {
      const img = await loadImage(src);
      return { img, src };
    } catch (err) {
      lastErr = err;
    }
  }
  throw lastErr ?? new Error('Failed to load any image candidate');
}

function compileShader(
  gl: WebGLRenderingContext | WebGL2RenderingContext,
  type: number,
  source: string
): WebGLShader {
  const shader = gl.createShader(type);
  if (!shader) throw new Error('Unable to create WebGL shader');
  gl.shaderSource(shader, source);
  gl.compileShader(shader);
  if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) {
    const info = gl.getShaderInfoLog(shader) || 'Unknown shader compile error';
    gl.deleteShader(shader);
    throw new Error(info);
  }
  return shader;
}

function linkProgram(
  gl: WebGLRenderingContext | WebGL2RenderingContext,
  vsSource: string,
  fsSource: string
): WebGLProgram {
  const vs = compileShader(gl, gl.VERTEX_SHADER, vsSource);
  const fs = compileShader(gl, gl.FRAGMENT_SHADER, fsSource);
  const prog = gl.createProgram();
  if (!prog) {
    gl.deleteShader(vs);
    gl.deleteShader(fs);
    throw new Error('Unable to create WebGL program');
  }
  gl.attachShader(prog, vs);
  gl.attachShader(prog, fs);
  gl.linkProgram(prog);
  gl.deleteShader(vs);
  gl.deleteShader(fs);
  if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) {
    const info = gl.getProgramInfoLog(prog) || 'Unknown program link error';
    gl.deleteProgram(prog);
    throw new Error(info);
  }
  return prog;
}

function createTexture2D(
  gl: WebGLRenderingContext | WebGL2RenderingContext,
  source: TexImageSource | null,
  width = 0,
  height = 0,
  enableMipmap = false
): WebGLTexture {
  const tex = gl.createTexture();
  if (!tex) throw new Error('Unable to create WebGL texture');
  gl.bindTexture(gl.TEXTURE_2D, tex);
  gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, 0);
  gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, 0);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
  if (source) {
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, source);
    if (enableMipmap) {
      gl.generateMipmap(gl.TEXTURE_2D);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR);
      const anisoExt =
        gl.getExtension('EXT_texture_filter_anisotropic') ||
        gl.getExtension('WEBKIT_EXT_texture_filter_anisotropic') ||
        gl.getExtension('MOZ_EXT_texture_filter_anisotropic');
      if (anisoExt) {
        const maxAniso = Number(gl.getParameter(anisoExt.MAX_TEXTURE_MAX_ANISOTROPY_EXT)) || 1;
        gl.texParameterf(
          gl.TEXTURE_2D,
          anisoExt.TEXTURE_MAX_ANISOTROPY_EXT,
          Math.min(8, Math.max(1, maxAniso))
        );
      }
    } else {
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
    }
  } else {
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
    gl.texImage2D(
      gl.TEXTURE_2D,
      0,
      gl.RGBA,
      width,
      height,
      0,
      gl.RGBA,
      gl.UNSIGNED_BYTE,
      null
    );
  }
  return tex;
}

// ============================================================================
// Canvas 2D Fallback Bevel LUT Cache (zero per-frame allocation)
// ============================================================================

interface Canvas2DBevelCache {
  cardW: number;
  cardH: number;
  /** Interleaved [localX, localY, srcOffsetX, srcOffsetY, chromaX, chromaY, specular, bevelWeight] */
  bevelPixels: Float32Array;
  count: number;
}

// ============================================================================
// Main Unified Renderer Class
// ============================================================================

export class LandscapeLiquidGlassRenderer {
  private readonly canvas: HTMLCanvasElement;
  private readonly getCardRect: () => CardRectCss | null;
  private readonly onModeChange?: (mode: LoginRenderMode) => void;
  private readonly forceMode?: 'webgl' | 'canvas2d';

  private mode: LoginRenderMode = 'static-clear';
  private reducedMotion: boolean;
  private destroyed = false;
  private paused = false;
  private rafId: number | null = null;

  // Loaded local assets
  private cleanBgImg: HTMLImageElement | null = null;
  private masksImg: HTMLImageElement | null = null;
  private brandMaskImg: HTMLImageElement | HTMLCanvasElement | null = null;
  private birdAtlasCanvas: HTMLCanvasElement | null = null;

  // Viewport & timing state
  private viewportW = 1440;
  private viewportH = 900;
  private dpr = 1;
  private cover: CoverTransform = computeCoverTransform(1440, 900);
  private lastCardRect: CardRectCss = { left: 0, top: 0, width: 0, height: 0, opacity: 1 };
  private readonly bevelPx = 30;
  private readonly refractPx = 13.5;

  private simTimeSec = 0;
  private lastTickPerfMs = 0;
  private lastRenderPerfMs = 0;
  private frameCount = 0;
  private avgFrameMs = 16.7;
  private targetFrameIntervalMs = 16.6; // Native 60fps cadence (clean integer step-down to 30fps)
  private webglVersion: 0 | 1 | 2 = 0;
  private loadedAssets = { bg: '', masks: '', brandMask: '' };
  private lastBirds: BirdFrameState[] = [];
  private webglContextLostCount = 0;

  // WebGL resources
  private gl: WebGLRenderingContext | WebGL2RenderingContext | null = null;
  private sceneProg: WebGLProgram | null = null;
  private birdProg: WebGLProgram | null = null;
  private compositeProg: WebGLProgram | null = null;
  private quadBuf: WebGLBuffer | null = null;
  private birdBuf: WebGLBuffer | null = null;
  private birdVertexData = new Float32Array(32 * 6 * 5); // up to 32 birds, 6 verts, 5 floats/vert
  private texCleanBg: WebGLTexture | null = null;
  private texMasks: WebGLTexture | null = null;
  private texBrandMask: WebGLTexture | null = null;
  private texBirdAtlas: WebGLTexture | null = null;
  private texSceneFbo: WebGLTexture | null = null;
  private sceneFbo: WebGLFramebuffer | null = null;
  private sceneFboW = SCENE_NATIVE_WIDTH;
  private sceneFboH = SCENE_NATIVE_HEIGHT;
  private maxTextureSize = 4096;

  // Cached WebGL uniform/attrib locations
  private locScene: {
    aPos: number;
    uCleanBg: WebGLUniformLocation | null;
    uMasks: WebGLUniformLocation | null;
    uBrandMask: WebGLUniformLocation | null;
    uTime: WebGLUniformLocation | null;
  } | null = null;

  private locBird: {
    aPos: number;
    aTexUv: number;
    aAlpha: number;
    uBirdAtlas: WebGLUniformLocation | null;
    uBrandMask: WebGLUniformLocation | null;
  } | null = null;

  private locComp: {
    aPos: number;
    uSceneTex: WebGLUniformLocation | null;
    uViewport: WebGLUniformLocation | null;
    uCoverRect: WebGLUniformLocation | null;
    uCardRect: WebGLUniformLocation | null;
    uCardAlpha: WebGLUniformLocation | null;
    uBevelPx: WebGLUniformLocation | null;
    uRefractPx: WebGLUniformLocation | null;
  } | null = null;

  // Canvas 2D fallback reusable buffers (zero per-frame allocations)
  private ctx2d: CanvasRenderingContext2D | null = null;
  private scene2dCanvas: HTMLCanvasElement | null = null;
  private scene2dCtx: CanvasRenderingContext2D | null = null;
  private scene2dW = 1920;
  private scene2dH = 1080;
  private brandOverlayCanvas: HTMLCanvasElement | null = null;
  private glassWorkCanvas: HTMLCanvasElement | null = null;
  private glassWorkCtx: CanvasRenderingContext2D | null = null;
  private glassWorkImageData: ImageData | null = null;
  private glassSrcCanvas: HTMLCanvasElement | null = null;
  private glassSrcCtx: CanvasRenderingContext2D | null = null;
  private glassBevelCache: Canvas2DBevelCache | null = null;

  // Bound event listeners for clean removal
  private readonly handleContextLost = (e: Event) => {
    e.preventDefault();
    this.webglContextLostCount += 1;
    this.disposeWebGLResources();
    // Gracefully downgrade to Canvas 2D or static clear glass without blocking login
    this.setMode('static-clear');
  };

  private readonly handleContextRestored = () => {
    if (this.destroyed) return;
    if (this.initWebGL()) {
      this.setMode('webgl');
      this.renderSingleFrame();
    }
  };

  constructor(options: RendererOptions) {
    this.canvas = options.canvas;
    this.getCardRect = options.getCardRect;
    this.reducedMotion = options.reducedMotion;
    this.forceMode = options.forceMode;
    this.onModeChange = options.onModeChange;
  }

  public async start(): Promise<void> {
    if (this.destroyed) return;
    try {
      const [cleanBgRes, masksRes, brandMaskRes] = await Promise.all([
        loadFirstAvailableImage(ASSET_CLEAN_BG_CANDIDATES),
        loadFirstAvailableImage(ASSET_MASKS_CANDIDATES),
        loadFirstAvailableImage(ASSET_BRAND_MASK_CANDIDATES).catch(() => {
          const fallback = document.createElement('canvas');
          fallback.width = 1;
          fallback.height = 1;
          const ctx = fallback.getContext('2d');
          if (ctx) {
            ctx.fillStyle = '#000000';
            ctx.fillRect(0, 0, 1, 1);
          }
          return { img: fallback as HTMLCanvasElement, src: 'inline:1x1-black' };
        }),
      ]);
      if (this.destroyed) return;

      this.cleanBgImg = cleanBgRes.img;
      this.masksImg = masksRes.img;
      this.brandMaskImg = brandMaskRes.img;
      this.loadedAssets = {
        bg: cleanBgRes.src,
        masks: masksRes.src,
        brandMask: brandMaskRes.src,
      };
      this.birdAtlasCanvas = createBirdSpriteAtlas();

      this.updateViewportSize();

      let initialized = false;
      if (this.forceMode !== 'canvas2d') {
        initialized = this.initWebGL();
        if (initialized) {
          this.setMode('webgl');
        }
      }

      if (!initialized) {
        initialized = this.initCanvas2D();
        if (initialized) {
          this.setMode('canvas2d');
        }
      }

      if (!initialized) {
        this.setMode('static-clear');
        return;
      }

      // Re-apply viewport backing size now that active backend & GPU limits are known
      this.updateViewportSize();

      this.lastTickPerfMs = performance.now();
      this.lastRenderPerfMs = 0;

      // Render immediate first frame so there is zero blank flash
      this.renderSingleFrame();

      if (!this.reducedMotion) {
        this.scheduleNextFrame();
      }
    } catch {
      if (!this.destroyed) {
        this.setMode('static-clear');
      }
    }
  }

  public setReducedMotion(reduced: boolean): void {
    if (this.reducedMotion === reduced) return;
    this.reducedMotion = reduced;
    if (reduced) {
      this.cancelLoop();
      this.renderSingleFrame();
    } else if (!this.paused && !this.destroyed && this.mode !== 'static-clear') {
      this.lastTickPerfMs = performance.now();
      this.scheduleNextFrame();
    }
  }

  public setPaused(paused: boolean): void {
    if (this.paused === paused) return;
    this.paused = paused;
    if (paused) {
      this.cancelLoop();
    } else if (!this.reducedMotion && !this.destroyed && this.mode !== 'static-clear') {
      this.lastTickPerfMs = performance.now();
      this.scheduleNextFrame();
    }
  }

  public notifyLayoutChange(): void {
    if (this.destroyed) return;
    this.updateViewportSize();
    if (this.mode !== 'static-clear') {
      this.renderSingleFrame();
    }
  }

  public getDiagnostics(): LoginSceneDiagnostics {
    return {
      mode: this.mode,
      running: this.rafId !== null && !this.paused && !this.reducedMotion,
      reducedMotion: this.reducedMotion,
      frameCount: this.frameCount,
      simTimeSec: Number(this.simTimeSec.toFixed(3)),
      avgFrameMs: Number(this.avgFrameMs.toFixed(2)),
      effectiveFps:
        this.avgFrameMs > 0 ? Number((1000 / Math.max(this.avgFrameMs, this.targetFrameIntervalMs)).toFixed(1)) : 0,
      dpr: this.dpr,
      viewport: { width: this.viewportW, height: this.viewportH },
      sceneResolution: this.mode === 'canvas2d'
        ? { width: this.scene2dW, height: this.scene2dH }
        : { width: this.sceneFboW, height: this.sceneFboH },
      canvasResolution: { width: this.canvas.width, height: this.canvas.height },
      cover: this.cover,
      cardRect: { ...this.lastCardRect },
      bevelPx: this.bevelPx,
      refractionStrengthPx: this.refractPx,
      birds: this.lastBirds.map((b) => ({
        id: b.id,
        species: b.species,
        u: Number(b.u.toFixed(4)),
        v: Number(b.v.toFixed(4)),
      })),
      webglVersion: this.webglVersion,
      loadedAssets: { ...this.loadedAssets },
      webglContextLostCount: this.webglContextLostCount,
    };
  }

  public destroy(): void {
    this.destroyed = true;
    this.cancelLoop();
    this.canvas.removeEventListener('webglcontextlost', this.handleContextLost);
    this.canvas.removeEventListener('webglcontextrestored', this.handleContextRestored);
    this.disposeWebGLResources();
    this.disposeCanvas2DResources();
    this.cleanBgImg = null;
    this.masksImg = null;
    this.brandMaskImg = null;
    this.birdAtlasCanvas = null;
  }

  private setMode(next: LoginRenderMode): void {
    if (this.mode === next) return;
    this.mode = next;
    this.onModeChange?.(next);
  }

  private cancelLoop(): void {
    if (this.rafId !== null) {
      cancelAnimationFrame(this.rafId);
      this.rafId = null;
    }
  }

  private scheduleNextFrame(): void {
    if (this.destroyed || this.paused || this.reducedMotion) return;
    if (this.rafId !== null) return;
    this.rafId = requestAnimationFrame(this.onAnimationFrame);
  }

  private readonly onAnimationFrame = (nowMs: number): void => {
    this.rafId = null;
    if (this.destroyed || this.paused || this.reducedMotion) return;

    const sinceLastRender = nowMs - this.lastRenderPerfMs;
    if (sinceLastRender < this.targetFrameIntervalMs - 1.5) {
      this.scheduleNextFrame();
      return;
    }

    // Clamp dt so returning from background tab never causes a jump
    const dtSec = Math.min(0.1, Math.max(0, (nowMs - this.lastTickPerfMs) / 1000));
    this.lastTickPerfMs = nowMs;
    this.simTimeSec += dtSec;

    const frameStart = performance.now();
    this.renderSingleFrame();
    const renderCostMs = performance.now() - frameStart;
    this.lastRenderPerfMs = nowMs;

    // Clean integer cadence governance (60fps <-> 30fps, avoiding 3:2 pulldown judder)
    this.avgFrameMs = this.avgFrameMs * 0.9 + Math.max(renderCostMs, 1) * 0.1;
    if (this.avgFrameMs > 20 && this.targetFrameIntervalMs < 33.3) {
      this.targetFrameIntervalMs = 33.3;
    } else if (this.avgFrameMs < 9 && this.targetFrameIntervalMs > 16.6) {
      this.targetFrameIntervalMs = 16.6;
    }

    this.scheduleNextFrame();
  };

  private updateViewportSize(): void {
    const rect = this.canvas.getBoundingClientRect();
    const cssW = Math.max(1, Math.round(rect.width || window.innerWidth || 1440));
    const cssH = Math.max(1, Math.round(rect.height || window.innerHeight || 900));
    // Support full 4K UHD (3840x2160) physical pixel output on HiDPI/Retina/4K displays
    const rawDpr = window.devicePixelRatio || 1;
    const maxDpr = this.mode === 'canvas2d' ? 1.5 : 2.0;
    const maxDim = Math.min(SCENE_NATIVE_WIDTH, this.maxTextureSize);
    const maxDprByRes = Math.min(maxDim / cssW, SCENE_NATIVE_HEIGHT / cssH);
    const cappedDpr = Math.max(1, Math.min(rawDpr, maxDpr, Math.max(1, maxDprByRes)));

    this.viewportW = cssW;
    this.viewportH = cssH;
    this.dpr = cappedDpr;
    this.cover = computeCoverTransform(cssW, cssH, SCENE_NATIVE_WIDTH, SCENE_NATIVE_HEIGHT);

    const targetW = Math.max(1, Math.min(maxDim, Math.round(cssW * cappedDpr)));
    const targetH = Math.max(1, Math.min(SCENE_NATIVE_HEIGHT, Math.round(cssH * cappedDpr)));
    if (this.canvas.width !== targetW || this.canvas.height !== targetH) {
      this.canvas.width = targetW;
      this.canvas.height = targetH;
    }
  }

  private renderSingleFrame(): void {
    if (this.destroyed) return;
    const rect = this.getCardRect();
    if (rect) {
      this.lastCardRect = rect;
    }

    this.lastBirds = evaluateBirdFlocks(this.simTimeSec);

    if (this.mode === 'webgl' && this.gl) {
      this.renderWebGLFrame();
      this.frameCount += 1;
    } else if (this.mode === 'canvas2d' && this.ctx2d) {
      this.renderCanvas2DFrame();
      this.frameCount += 1;
    }
  }

  // ==========================================================================
  // WebGL Implementation
  // ==========================================================================

  private initWebGL(): boolean {
    if (!this.cleanBgImg || !this.masksImg || !this.brandMaskImg || !this.birdAtlasCanvas) {
      return false;
    }

    const attrs: WebGLContextAttributes = {
      alpha: false,
      antialias: false,
      depth: false,
      stencil: false,
      preserveDrawingBuffer: false,
      powerPreference: 'default',
    };

    const gl2 = this.canvas.getContext('webgl2', attrs) as WebGL2RenderingContext | null;
    const gl: WebGLRenderingContext | WebGL2RenderingContext | null =
      gl2 ||
      (this.canvas.getContext('webgl', attrs) as WebGLRenderingContext | null) ||
      (this.canvas.getContext('experimental-webgl', attrs) as WebGLRenderingContext | null);

    if (!gl) return false;
    const isWebGL2 = Boolean(gl2);
    this.webglVersion = isWebGL2 ? 2 : 1;

    try {
      this.gl = gl;
      this.canvas.addEventListener('webglcontextlost', this.handleContextLost, false);
      this.canvas.addEventListener('webglcontextrestored', this.handleContextRestored, false);

      this.sceneProg = linkProgram(gl, FULLSCREEN_VS, SCENE_FS);
      this.birdProg = linkProgram(gl, BIRD_VS, BIRD_FS);
      this.compositeProg = linkProgram(gl, FULLSCREEN_VS, COMPOSITE_GLASS_FS);

      // Static fullscreen quad [-1, 1]
      this.quadBuf = gl.createBuffer();
      gl.bindBuffer(gl.ARRAY_BUFFER, this.quadBuf);
      gl.bufferData(
        gl.ARRAY_BUFFER,
        new Float32Array([-1, -1, 1, -1, -1, 1, -1, 1, 1, -1, 1, 1]),
        gl.STATIC_DRAW
      );

      // Dynamic bird batch buffer
      this.birdBuf = gl.createBuffer();
      gl.bindBuffer(gl.ARRAY_BUFFER, this.birdBuf);
      gl.bufferData(gl.ARRAY_BUFFER, this.birdVertexData.byteLength, gl.DYNAMIC_DRAW);

      // Upload textures once (WebGL2 enables NPOT trilinear mipmaps + anisotropic filtering)
      this.texCleanBg = createTexture2D(gl, this.cleanBgImg, 0, 0, isWebGL2);
      this.texMasks = createTexture2D(gl, this.masksImg, 0, 0, isWebGL2);
      this.texBrandMask = createTexture2D(gl, this.brandMaskImg, 0, 0, isWebGL2);
      this.texBirdAtlas = createTexture2D(gl, this.birdAtlasCanvas, 0, 0, isWebGL2);

      // Offscreen FBO at native 4K (3840x2160), safely bounded by GPU MAX_TEXTURE_SIZE
      const gpuMaxTex = Number(gl.getParameter(gl.MAX_TEXTURE_SIZE)) || 4096;
      this.maxTextureSize = gpuMaxTex;
      if (gpuMaxTex >= SCENE_NATIVE_WIDTH) {
        this.sceneFboW = SCENE_NATIVE_WIDTH;
        this.sceneFboH = SCENE_NATIVE_HEIGHT;
      } else {
        this.sceneFboW = Math.max(1024, Math.min(SCENE_NATIVE_WIDTH, gpuMaxTex));
        this.sceneFboH = Math.round((this.sceneFboW * SCENE_NATIVE_HEIGHT) / SCENE_NATIVE_WIDTH);
      }
      this.texSceneFbo = createTexture2D(gl, null, this.sceneFboW, this.sceneFboH);
      this.sceneFbo = gl.createFramebuffer();
      gl.bindFramebuffer(gl.FRAMEBUFFER, this.sceneFbo);
      gl.framebufferTexture2D(
        gl.FRAMEBUFFER,
        gl.COLOR_ATTACHMENT0,
        gl.TEXTURE_2D,
        this.texSceneFbo,
        0
      );
      if (gl.checkFramebufferStatus(gl.FRAMEBUFFER) !== gl.FRAMEBUFFER_COMPLETE) {
        throw new Error('Scene FBO incomplete');
      }
      gl.bindFramebuffer(gl.FRAMEBUFFER, null);

      this.locScene = {
        aPos: gl.getAttribLocation(this.sceneProg, 'aPos'),
        uCleanBg: gl.getUniformLocation(this.sceneProg, 'uCleanBg'),
        uMasks: gl.getUniformLocation(this.sceneProg, 'uMasks'),
        uBrandMask: gl.getUniformLocation(this.sceneProg, 'uBrandMask'),
        uTime: gl.getUniformLocation(this.sceneProg, 'uTime'),
      };

      this.locBird = {
        aPos: gl.getAttribLocation(this.birdProg, 'aPos'),
        aTexUv: gl.getAttribLocation(this.birdProg, 'aTexUv'),
        aAlpha: gl.getAttribLocation(this.birdProg, 'aAlpha'),
        uBirdAtlas: gl.getUniformLocation(this.birdProg, 'uBirdAtlas'),
        uBrandMask: gl.getUniformLocation(this.birdProg, 'uBrandMask'),
      };

      this.locComp = {
        aPos: gl.getAttribLocation(this.compositeProg, 'aPos'),
        uSceneTex: gl.getUniformLocation(this.compositeProg, 'uSceneTex'),
        uViewport: gl.getUniformLocation(this.compositeProg, 'uViewport'),
        uCoverRect: gl.getUniformLocation(this.compositeProg, 'uCoverRect'),
        uCardRect: gl.getUniformLocation(this.compositeProg, 'uCardRect'),
        uCardAlpha: gl.getUniformLocation(this.compositeProg, 'uCardAlpha'),
        uBevelPx: gl.getUniformLocation(this.compositeProg, 'uBevelPx'),
        uRefractPx: gl.getUniformLocation(this.compositeProg, 'uRefractPx'),
      };

      return true;
    } catch {
      this.disposeWebGLResources();
      return false;
    }
  }

  private renderWebGLFrame(): void {
    const gl = this.gl;
    if (
      !gl ||
      gl.isContextLost() ||
      !this.sceneProg ||
      !this.birdProg ||
      !this.compositeProg ||
      !this.locScene ||
      !this.locBird ||
      !this.locComp
    ) {
      return;
    }

    // ---- Pass 1A: Dynamic Landscape to 4K Offscreen FBO ----
    gl.bindFramebuffer(gl.FRAMEBUFFER, this.sceneFbo);
    gl.viewport(0, 0, this.sceneFboW, this.sceneFboH);
    gl.disable(gl.BLEND);

    gl.useProgram(this.sceneProg);
    gl.bindBuffer(gl.ARRAY_BUFFER, this.quadBuf);
    gl.enableVertexAttribArray(this.locScene.aPos);
    gl.vertexAttribPointer(this.locScene.aPos, 2, gl.FLOAT, false, 0, 0);

    gl.activeTexture(gl.TEXTURE0);
    gl.bindTexture(gl.TEXTURE_2D, this.texCleanBg);
    gl.uniform1i(this.locScene.uCleanBg, 0);

    gl.activeTexture(gl.TEXTURE1);
    gl.bindTexture(gl.TEXTURE_2D, this.texMasks);
    gl.uniform1i(this.locScene.uMasks, 1);

    gl.activeTexture(gl.TEXTURE2);
    gl.bindTexture(gl.TEXTURE_2D, this.texBrandMask);
    gl.uniform1i(this.locScene.uBrandMask, 2);

    gl.uniform1f(this.locScene.uTime, this.simTimeSec);
    gl.drawArrays(gl.TRIANGLES, 0, 6);

    // ---- Pass 1B: Live Flying Crane & Distant Bird Flocks into Scene FBO ----
    let vCount = 0;
    const data = this.birdVertexData;
    const invCols = 1 / SPRITE_COLS;
    const invRows = 1 / SPRITE_ROWS;

    for (const b of this.lastBirds) {
      // Skip completely offscreen birds for efficiency
      if (b.u < -0.10 || b.u > 1.10) continue;

      const col = Math.floor(b.wingFrame) % SPRITE_COLS;
      const row = b.species === 'crane' ? 0 : 1;
      const u0 = col * invCols;
      const u1 = (col + 1) * invCols;
      const v0 = row * invRows;
      const v1 = (row + 1) * invRows;

      const hw = b.widthU * 0.5;
      const hh = b.heightV * 0.5;
      const cosT = Math.cos(b.tiltRad);
      const sinT = Math.sin(b.tiltRad);
      // Correct aspect ratio when rotating in UV space
      const aspect = SCENE_NATIVE_WIDTH / SCENE_NATIVE_HEIGHT;

      const corners: [number, number, number, number][] = [
        [-hw, -hh, u0, v0],
        [hw, -hh, u1, v0],
        [-hw, hh, u0, v1],
        [-hw, hh, u0, v1],
        [hw, -hh, u1, v0],
        [hw, hh, u1, v1],
      ];

      for (let i = 0; i < 6; i++) {
        const [lx, ly, tu, tv] = corners[i];
        const rx = lx * cosT - (ly / aspect) * sinT;
        const ry = lx * aspect * sinT + ly * cosT;
        const idx = vCount * 5;
        data[idx] = b.u + rx;
        data[idx + 1] = b.v + ry;
        data[idx + 2] = tu;
        data[idx + 3] = tv;
        data[idx + 4] = b.alpha;
        vCount += 1;
      }
    }

    if (vCount > 0) {
      gl.enable(gl.BLEND);
      gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
      gl.useProgram(this.birdProg);
      gl.bindBuffer(gl.ARRAY_BUFFER, this.birdBuf);
      gl.bufferSubData(gl.ARRAY_BUFFER, 0, data.subarray(0, vCount * 5));

      const stride = 5 * 4;
      gl.enableVertexAttribArray(this.locBird.aPos);
      gl.vertexAttribPointer(this.locBird.aPos, 2, gl.FLOAT, false, stride, 0);
      gl.enableVertexAttribArray(this.locBird.aTexUv);
      gl.vertexAttribPointer(this.locBird.aTexUv, 2, gl.FLOAT, false, stride, 8);
      gl.enableVertexAttribArray(this.locBird.aAlpha);
      gl.vertexAttribPointer(this.locBird.aAlpha, 1, gl.FLOAT, false, stride, 16);

      gl.activeTexture(gl.TEXTURE0);
      gl.bindTexture(gl.TEXTURE_2D, this.texBirdAtlas);
      gl.uniform1i(this.locBird.uBirdAtlas, 0);

      gl.activeTexture(gl.TEXTURE1);
      gl.bindTexture(gl.TEXTURE_2D, this.texBrandMask);
      gl.uniform1i(this.locBird.uBrandMask, 1);

      gl.drawArrays(gl.TRIANGLES, 0, vCount);
      gl.disableVertexAttribArray(this.locBird.aTexUv);
      gl.disableVertexAttribArray(this.locBird.aAlpha);
      gl.disable(gl.BLEND);
    }

    // ---- Pass 2: Full-Viewport Cover + Real-Time Clear Liquid Glass Refraction ----
    gl.bindFramebuffer(gl.FRAMEBUFFER, null);
    gl.viewport(0, 0, this.canvas.width, this.canvas.height);

    gl.useProgram(this.compositeProg);
    gl.bindBuffer(gl.ARRAY_BUFFER, this.quadBuf);
    gl.enableVertexAttribArray(this.locComp.aPos);
    gl.vertexAttribPointer(this.locComp.aPos, 2, gl.FLOAT, false, 0, 0);

    gl.activeTexture(gl.TEXTURE0);
    gl.bindTexture(gl.TEXTURE_2D, this.texSceneFbo);
    gl.uniform1i(this.locComp.uSceneTex, 0);

    gl.uniform2f(this.locComp.uViewport, this.viewportW, this.viewportH);
    gl.uniform4f(
      this.locComp.uCoverRect,
      this.cover.offsetX,
      this.cover.offsetY,
      this.cover.drawWidth,
      this.cover.drawHeight
    );
    gl.uniform4f(
      this.locComp.uCardRect,
      this.lastCardRect.left,
      this.lastCardRect.top,
      this.lastCardRect.width,
      this.lastCardRect.height
    );
    gl.uniform1f(this.locComp.uCardAlpha, this.lastCardRect.opacity);
    gl.uniform1f(this.locComp.uBevelPx, this.bevelPx);
    gl.uniform1f(this.locComp.uRefractPx, this.refractPx);

    gl.drawArrays(gl.TRIANGLES, 0, 6);
  }

  private disposeWebGLResources(): void {
    const gl = this.gl;
    if (!gl) return;
    if (this.sceneProg) gl.deleteProgram(this.sceneProg);
    if (this.birdProg) gl.deleteProgram(this.birdProg);
    if (this.compositeProg) gl.deleteProgram(this.compositeProg);
    if (this.quadBuf) gl.deleteBuffer(this.quadBuf);
    if (this.birdBuf) gl.deleteBuffer(this.birdBuf);
    if (this.texCleanBg) gl.deleteTexture(this.texCleanBg);
    if (this.texMasks) gl.deleteTexture(this.texMasks);
    if (this.texBrandMask) gl.deleteTexture(this.texBrandMask);
    if (this.texBirdAtlas) gl.deleteTexture(this.texBirdAtlas);
    if (this.texSceneFbo) gl.deleteTexture(this.texSceneFbo);
    if (this.sceneFbo) gl.deleteFramebuffer(this.sceneFbo);

    this.sceneProg = null;
    this.birdProg = null;
    this.compositeProg = null;
    this.quadBuf = null;
    this.birdBuf = null;
    this.texCleanBg = null;
    this.texMasks = null;
    this.texBrandMask = null;
    this.texBirdAtlas = null;
    this.texSceneFbo = null;
    this.sceneFbo = null;
    this.gl = null;
    this.webglVersion = 0;
  }

  // ==========================================================================
  // Canvas 2D Fallback Implementation (Genuine Live Scene + Real Pixel Refraction)
  // ==========================================================================

  private initCanvas2D(): boolean {
    if (!this.cleanBgImg || !this.brandMaskImg || !this.birdAtlasCanvas) return false;
    const ctx = this.canvas.getContext('2d', { alpha: false });
    if (!ctx) return false;

    this.ctx2d = ctx;

    this.scene2dW = 1920;
    this.scene2dH = 1080;

    this.scene2dCanvas = document.createElement('canvas');
    this.scene2dCanvas.width = this.scene2dW;
    this.scene2dCanvas.height = this.scene2dH;
    this.scene2dCtx = this.scene2dCanvas.getContext('2d', { alpha: false });
    if (!this.scene2dCtx) return false;

    // Build reusable crisp Brand Protection Overlay canvas (Logo + Calligraphy only)
    const bCanvas = document.createElement('canvas');
    bCanvas.width = this.scene2dW;
    bCanvas.height = this.scene2dH;
    const bCtx = bCanvas.getContext('2d');
    if (bCtx) {
      bCtx.drawImage(this.cleanBgImg, 0, 0, this.scene2dW, this.scene2dH);
      const baseImg = bCtx.getImageData(0, 0, this.scene2dW, this.scene2dH);

      const mCanvas = document.createElement('canvas');
      mCanvas.width = this.scene2dW;
      mCanvas.height = this.scene2dH;
      const mCtx = mCanvas.getContext('2d');
      if (mCtx) {
        mCtx.drawImage(this.brandMaskImg, 0, 0, this.scene2dW, this.scene2dH);
        const maskImg = mCtx.getImageData(0, 0, this.scene2dW, this.scene2dH);
        const bd = baseImg.data;
        const md = maskImg.data;
        for (let i = 0; i < bd.length; i += 4) {
          bd[i + 3] = md[i]; // Grayscale protection mask -> alpha
        }
        bCtx.putImageData(baseImg, 0, 0);
        this.brandOverlayCanvas = bCanvas;
      }
    }

    this.glassWorkCanvas = document.createElement('canvas');
    this.glassSrcCanvas = document.createElement('canvas');
    return true;
  }

  private ensureCanvas2DBevelCache(cardW: number, cardH: number): Canvas2DBevelCache {
    if (
      this.glassBevelCache &&
      this.glassBevelCache.cardW === cardW &&
      this.glassBevelCache.cardH === cardH
    ) {
      return this.glassBevelCache;
    }

    // Precompute ONLY bevel pixels (edgeDist < bevelPx) so interior copies at 0 cost!
    const bevel = Math.min(this.bevelPx, Math.floor(Math.min(cardW, cardH) * 0.12));
    const maxCount = cardW * cardH - Math.max(0, cardW - 2 * bevel) * Math.max(0, cardH - 2 * bevel);
    const buf = new Float32Array(Math.max(1, maxCount) * 8);
    let count = 0;

    for (let y = 0; y < cardH; y++) {
      const inVertBevel = y < bevel || y >= cardH - bevel;
      for (let x = 0; x < cardW; x++) {
        if (!inVertBevel && x >= bevel && x < cardW - bevel) {
          x = cardW - bevel - 1;
          continue;
        }
        const s = evaluateClearGlassPixel(x + 0.5, y + 0.5, cardW, cardH, bevel, this.refractPx);
        const idx = count * 8;
        buf[idx] = x;
        buf[idx + 1] = y;
        buf[idx + 2] = s.dispX;
        buf[idx + 3] = s.dispY;
        buf[idx + 4] = s.chromaX;
        buf[idx + 5] = s.chromaY;
        buf[idx + 6] = s.specular;
        buf[idx + 7] = s.bevelWeight;
        count += 1;
      }
    }

    this.glassBevelCache = { cardW, cardH, bevelPixels: buf, count };
    return this.glassBevelCache;
  }

  private renderCanvas2DFrame(): void {
    const ctx = this.ctx2d;
    const sCtx = this.scene2dCtx;
    if (!ctx || !sCtx || !this.cleanBgImg || !this.birdAtlasCanvas || !this.scene2dCanvas) {
      return;
    }

    const t = this.simTimeSec;

    // ---- Pass 1: Composite Live Dynamic Landscape on Hi-Res scene2dCanvas ----
    const sw = this.scene2dW;
    const sh = this.scene2dH;
    const sx = sw / 1024;
    const sy = sh / 576;
    const srcImgW = this.cleanBgImg.naturalWidth || sw;
    const srcImgH = this.cleanBgImg.naturalHeight || sh;

    sCtx.globalCompositeOperation = 'source-over';
    sCtx.globalAlpha = 1;
    sCtx.imageSmoothingEnabled = true;
    sCtx.imageSmoothingQuality = 'high';
    sCtx.drawImage(this.cleanBgImg, 0, 0, sw, sh);

    // 1. Subtle sky cloud wisps drifting right-to-left
    sCtx.save();
    for (let i = 0; i < 5; i++) {
      const span = sw + 440 * sx;
      const cx =
        sw +
        200 * sx -
        (((t * (6.2 + i * 1.4) * sx + i * 245 * sx) % span) + span) % span;
      const cy = (58 + i * 32 + Math.sin(t * 0.14 + i * 1.3) * 6) * sy;
      const rx = (145 + (i % 3) * 52) * sx;
      const ry = (26 + (i % 2) * 14) * sy;
      const grad = sCtx.createRadialGradient(cx, cy, 8 * sx, cx, cy, rx);
      grad.addColorStop(0, 'rgba(252, 254, 255, 0.16)');
      grad.addColorStop(0.55, 'rgba(244, 250, 255, 0.07)');
      grad.addColorStop(1, 'rgba(244, 250, 255, 0)');
      sCtx.fillStyle = grad;
      sCtx.beginPath();
      sCtx.ellipse(cx, cy, rx, ry, 0, 0, Math.PI * 2);
      sCtx.fill();
    }
    sCtx.restore();

    // 2. Multi-layer mountain valley mist ribbons
    sCtx.save();
    for (let i = 0; i < 6; i++) {
      const layerSpeed = (i < 3 ? 9.5 + i * 2.1 : 15.0 + (i - 3) * 2.8) * sx;
      const span = sw + 520 * sx;
      const mx =
        sw +
        240 * sx -
        (((t * layerSpeed + i * 210 * sx) % span) + span) % span;
      const my = (295 + i * 26 + Math.sin(t * 0.22 + i * 1.7) * 5) * sy;
      const rx = (180 + (i % 3) * 45) * sx;
      const ry = (18 + (i % 2) * 9) * sy;
      const grad = sCtx.createRadialGradient(mx, my, 6 * sx, mx, my, rx);
      grad.addColorStop(0, 'rgba(245, 250, 255, 0.22)');
      grad.addColorStop(0.6, 'rgba(238, 246, 255, 0.08)');
      grad.addColorStop(1, 'rgba(238, 246, 255, 0)');
      sCtx.fillStyle = grad;
      sCtx.beginPath();
      sCtx.ellipse(mx, my, rx, ry, 0, 0, Math.PI * 2);
      sCtx.fill();
    }
    sCtx.restore();

    // 3. Lake water horizontal perspective ripple strips strictly below shoreline
    const waterTop = Math.round(466 * sy);
    const stripH = Math.max(2, Math.round(2 * sy));
    for (let y = waterTop; y < sh; y += stripH) {
      const refY = y / sy;
      const depth = (y - waterTop) / (sh - waterTop);
      const wave =
        Math.sin(refY * (0.28 - depth * 0.14) + t * 0.85) * 0.6 +
        Math.cos(refY * 0.16 - t * 0.58 + depth * 4.0) * 0.4;
      const dx = wave * (0.5 + depth * 3.2) * sx;
      const srcY = (y / sh) * srcImgH;
      const srcStripH = (stripH / sh) * srcImgH;
      sCtx.drawImage(
        this.cleanBgImg,
        0,
        srcY,
        srcImgW,
        srcStripH,
        dx,
        y,
        sw,
        stripH
      );
    }

    // 4. Live right-to-left flying cranes & distant birds
    for (const b of this.lastBirds) {
      if (b.u < -0.10 || b.u > 1.10) continue;
      const col = Math.floor(b.wingFrame) % SPRITE_COLS;
      const row = b.species === 'crane' ? 0 : 1;
      const dw = b.widthU * sw;
      const dh = b.heightV * sh;
      const dx = b.u * sw;
      const dy = b.v * sh;

      sCtx.save();
      sCtx.globalAlpha = b.alpha;
      sCtx.translate(dx, dy);
      if (b.tiltRad !== 0) sCtx.rotate(b.tiltRad);
      sCtx.drawImage(
        this.birdAtlasCanvas,
        col * SPRITE_CELL_W,
        row * SPRITE_CELL_H,
        SPRITE_CELL_W,
        SPRITE_CELL_H,
        -dw * 0.5,
        -dh * 0.5,
        dw,
        dh
      );
      sCtx.restore();
    }

    // 5. Crisp Brand Protection Overlay (Logo + "瑞泽一生 众享美好")
    if (this.brandOverlayCanvas) {
      sCtx.globalAlpha = 1;
      sCtx.drawImage(this.brandOverlayCanvas, 0, 0);
    }

    // ---- Pass 2: Full-Viewport Cover Projection ----
    ctx.setTransform(this.dpr, 0, 0, this.dpr, 0, 0);
    ctx.imageSmoothingEnabled = true;
    ctx.imageSmoothingQuality = 'high';
    ctx.drawImage(
      this.scene2dCanvas,
      this.cover.offsetX,
      this.cover.offsetY,
      this.cover.drawWidth,
      this.cover.drawHeight
    );

    // ---- Pass 2B: Real Pixel-Displacement Clear Liquid Glass inside Card Rect ----
    const card = this.lastCardRect;
    if (card.width <= 4 || card.height <= 4 || card.opacity <= 0.01) return;
    if (!this.glassWorkCanvas || !this.glassSrcCanvas) return;

    const cw = Math.round(card.width);
    const ch = Math.round(card.height);
    const pad = Math.ceil(this.refractPx + 4);
    const srcW = cw + pad * 2;
    const srcH = ch + pad * 2;

    if (this.glassWorkCanvas.width !== cw || this.glassWorkCanvas.height !== ch) {
      this.glassWorkCanvas.width = cw;
      this.glassWorkCanvas.height = ch;
      this.glassWorkCtx = this.glassWorkCanvas.getContext('2d');
      this.glassWorkImageData = this.glassWorkCtx
        ? this.glassWorkCtx.createImageData(cw, ch)
        : null;
    }
    if (this.glassSrcCanvas.width !== srcW || this.glassSrcCanvas.height !== srcH) {
      this.glassSrcCanvas.width = srcW;
      this.glassSrcCanvas.height = srcH;
      this.glassSrcCtx = this.glassSrcCanvas.getContext('2d', { willReadFrequently: true });
    }

    const gCtx = this.glassWorkCtx;
    const srcCtx = this.glassSrcCtx;
    const dstImg = this.glassWorkImageData;
    if (!gCtx || !srcCtx || !dstImg) return;

    // Sample the live dynamic scene around the card (with margin for refraction lookup)
    const srcCssX = card.left - pad;
    const srcCssY = card.top - pad;
    const u0 = (srcCssX - this.cover.offsetX) / this.cover.drawWidth;
    const v0 = (srcCssY - this.cover.offsetY) / this.cover.drawHeight;
    const uSpan = srcW / this.cover.drawWidth;
    const vSpan = srcH / this.cover.drawHeight;

    srcCtx.drawImage(
      this.scene2dCanvas,
      Math.max(0, u0 * sw),
      Math.max(0, v0 * sh),
      Math.max(1, uSpan * sw),
      Math.max(1, vSpan * sh),
      0,
      0,
      srcW,
      srcH
    );

    const srcData = srcCtx.getImageData(0, 0, srcW, srcH).data;
    const dstData = dstImg.data;

    // 1. Interior pixels: 1:1 crystal-clear copy with ultra-subtle clear glass transmission
    for (let y = 0; y < ch; y++) {
      const sy = y + pad;
      for (let x = 0; x < cw; x++) {
        const sx = x + pad;
        const si = (sy * srcW + sx) * 4;
        const di = (y * cw + x) * 4;
        dstData[di] = srcData[si] + (249 - srcData[si]) * 0.095;
        dstData[di + 1] = srcData[si + 1] + (252 - srcData[si + 1]) * 0.095;
        dstData[di + 2] = srcData[si + 2] + (255 - srcData[si + 2]) * 0.095;
        dstData[di + 3] = 255;
      }
    }

    // 2. Bevel pixels: Bilinear pixel-displacement optical refraction + Fresnel specular
    const cache = this.ensureCanvas2DBevelCache(cw, ch);
    const lut = cache.bevelPixels;
    for (let i = 0; i < cache.count; i++) {
      const k = i * 8;
      const x = lut[k];
      const y = lut[k + 1];
      const dispX = lut[k + 2];
      const dispY = lut[k + 3];
      const spec = lut[k + 6];
      const bWeight = lut[k + 7];

      const fx = Math.max(0, Math.min(srcW - 1.001, x + pad + dispX));
      const fy = Math.max(0, Math.min(srcH - 1.001, y + pad + dispY));
      const x0 = fx | 0;
      const y0 = fy | 0;
      const tx = fx - x0;
      const ty = fy - y0;

      const i00 = (y0 * srcW + x0) * 4;
      const i10 = i00 + 4;
      const i01 = i00 + srcW * 4;
      const i11 = i01 + 4;

      const w00 = (1 - tx) * (1 - ty);
      const w10 = tx * (1 - ty);
      const w01 = (1 - tx) * ty;
      const w11 = tx * ty;

      let r = srcData[i00] * w00 + srcData[i10] * w10 + srcData[i01] * w01 + srcData[i11] * w11;
      let g = srcData[i00 + 1] * w00 + srcData[i10 + 1] * w10 + srcData[i01 + 1] * w01 + srcData[i11 + 1] * w11;
      let b = srcData[i00 + 2] * w00 + srcData[i10 + 2] * w10 + srcData[i01 + 2] * w01 + srcData[i11 + 2] * w11;

      const glaze = 0.095 + bWeight * 0.11 + spec * 0.55;
      r += (253 - r) * glaze;
      g += (254 - g) * glaze;
      b += (255 - b) * glaze;

      const di = (y * cw + x) * 4;
      dstData[di] = r;
      dstData[di + 1] = g;
      dstData[di + 2] = b;
      dstData[di + 3] = 255;
    }

    gCtx.putImageData(dstImg, 0, 0);

    ctx.save();
    ctx.globalAlpha = card.opacity;
    ctx.drawImage(this.glassWorkCanvas, card.left, card.top, card.width, card.height);
    // Crisp top/left specular hairline
    ctx.strokeStyle = 'rgba(255, 255, 255, 0.85)';
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(card.left + 0.5, card.top + card.height);
    ctx.lineTo(card.left + 0.5, card.top + 0.5);
    ctx.lineTo(card.left + card.width, card.top + 0.5);
    ctx.stroke();
    ctx.restore();
  }

  private disposeCanvas2DResources(): void {
    this.ctx2d = null;
    this.scene2dCanvas = null;
    this.scene2dCtx = null;
    this.brandOverlayCanvas = null;
    this.glassWorkCanvas = null;
    this.glassWorkCtx = null;
    this.glassWorkImageData = null;
    this.glassSrcCanvas = null;
    this.glassSrcCtx = null;
    this.glassBevelCache = null;
  }
}

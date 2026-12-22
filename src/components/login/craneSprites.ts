/**
 * Generates a local, zero-dependency, 16-frame wingbeat sprite atlas for:
 *  - Row 0: Oriental white cranes (matching RUI_wallpaper.jpg plumage, slender
 *           left-facing neck, luminous white upper wings, cool slate-blue
 *           underside shadow, fine ink-slate primary wingtip feathers, and
 *           delicate trailing legs).
 *  - Row 1: Distant valley bird silhouettes (muted slate-indigo ink wash).
 *
 * Rendered once at initialization onto a reusable offscreen HTMLCanvasElement
 * and uploaded to WebGL or blitted by Canvas 2D — zero per-frame path drawing
 * and zero external network assets.
 */

export const SPRITE_COLS = 16;
export const SPRITE_ROWS = 2;
export const SPRITE_CELL_W = 256;
export const SPRITE_CELL_H = 224;
const SPRITE_VECTOR_SCALE = SPRITE_CELL_W / 96;

function drawCraneFrame(
  ctx: CanvasRenderingContext2D,
  cx: number,
  cy: number,
  phase01: number
): void {
  // Smooth asymmetric avian wingbeat curve (slightly crisper downstroke, buoyant upstroke)
  const theta = phase01 * Math.PI * 2;
  const stroke = Math.sin(theta) + 0.18 * Math.sin(theta * 2 - 0.4);
  // Wingtip vertical lift: negative = wings raised high, positive = wings swept down
  const wingLift = -stroke * 24.5;
  const innerBend = -stroke * 12.0;
  const farWingLift = -Math.sin(theta + 0.24) * 21.5;

  ctx.save();
  ctx.translate(cx, cy + stroke * 1.4 * SPRITE_VECTOR_SCALE);
  ctx.scale(SPRITE_VECTOR_SCALE, SPRITE_VECTOR_SCALE);

  // 1. Far (rear) wing — slightly cooler blue-gray atmospheric shadow for 3D depth
  ctx.save();
  ctx.beginPath();
  ctx.moveTo(2, -1);
  ctx.quadraticCurveTo(9, farWingLift * 0.58 - 5, 19, farWingLift - 4);
  ctx.quadraticCurveTo(25, farWingLift - 1, 21, farWingLift * 0.48 + 2);
  ctx.quadraticCurveTo(13, farWingLift * 0.18 + 3, 5, 2);
  ctx.closePath();
  const farGrad = ctx.createLinearGradient(4, 2, 20, farWingLift - 4);
  farGrad.addColorStop(0, 'rgba(186, 205, 226, 0.90)');
  farGrad.addColorStop(0.7, 'rgba(232, 242, 252, 0.92)');
  farGrad.addColorStop(1, 'rgba(124, 146, 174, 0.82)');
  ctx.fillStyle = farGrad;
  ctx.fill();
  ctx.restore();

  // 2. Trailing slender crane legs (extending gently behind tail to the right)
  ctx.save();
  ctx.strokeStyle = 'rgba(118, 134, 158, 0.72)';
  ctx.lineWidth = 1.15;
  ctx.lineCap = 'round';
  ctx.beginPath();
  ctx.moveTo(14, 2.2);
  ctx.lineTo(28, 4.4);
  ctx.moveTo(13, 3.0);
  ctx.lineTo(26, 5.5);
  ctx.stroke();
  ctx.restore();

  // 3. Slender white crane body, outstretched neck pointing LEFT, subtle dark beak
  ctx.save();
  const bodyGrad = ctx.createLinearGradient(-22, -4, 16, 6);
  bodyGrad.addColorStop(0, 'rgba(252, 254, 255, 0.98)');
  bodyGrad.addColorStop(0.55, 'rgba(240, 247, 255, 0.96)');
  bodyGrad.addColorStop(1, 'rgba(176, 196, 218, 0.92)');
  ctx.fillStyle = bodyGrad;
  ctx.beginPath();
  // Head & slender neck extending leftward
  ctx.moveTo(-25, -1.2);
  ctx.quadraticCurveTo(-15, -3.2, -5, -2.5);
  ctx.quadraticCurveTo(4, -3.6, 14, -0.4);
  // Tail tuft
  ctx.lineTo(18.5, 1.4);
  ctx.quadraticCurveTo(11, 4.5, 1, 4.2);
  ctx.quadraticCurveTo(-9, 3.2, -16, 0.6);
  ctx.quadraticCurveTo(-21, 0.0, -25, -1.2);
  ctx.closePath();
  ctx.fill();

  // Subtle underside body shadow for crisp contrast against white clouds
  ctx.fillStyle = 'rgba(128, 149, 178, 0.56)';
  ctx.beginPath();
  ctx.moveTo(-12, 0.8);
  ctx.quadraticCurveTo(2, 4.8, 15, 1.8);
  ctx.quadraticCurveTo(4, 2.6, -12, 0.8);
  ctx.closePath();
  ctx.fill();

  // Fine dark crane beak pointing left
  ctx.strokeStyle = 'rgba(92, 106, 128, 0.82)';
  ctx.lineWidth = 1.1;
  ctx.beginPath();
  ctx.moveTo(-24.5, -1.2);
  ctx.lineTo(-30.5, -0.4);
  ctx.stroke();

  // Subtle dark-slate tail accent
  ctx.fillStyle = 'rgba(96, 114, 140, 0.65)';
  ctx.beginPath();
  ctx.ellipse(15.5, 1.3, 3.2, 1.35, 0.12, 0, Math.PI * 2);
  ctx.fill();
  ctx.restore();

  // 4. Near (foreground) broad Oriental crane wing with feathered silhouette
  ctx.save();
  const tipX = 11 + Math.abs(stroke) * 4.5;
  const tipY = wingLift;
  const wristX = -3.5;
  const wristY = innerBend - 2.0;

  ctx.beginPath();
  ctx.moveTo(-5, -0.5);
  // Leading edge from shoulder to wrist to wingtip
  ctx.quadraticCurveTo(wristX - 1.5, wristY - 2.5, tipX - 3, tipY - 2.2);
  // Primary feathers tip curve
  ctx.quadraticCurveTo(tipX + 6.5, tipY + 0.5, tipX + 4.5, tipY + 5.2);
  // Trailing edge feathers back toward body
  ctx.quadraticCurveTo(8, innerBend * 0.55 + 6.5, 9, 2.8);
  ctx.quadraticCurveTo(1, 3.6, -5, -0.5);
  ctx.closePath();

  const wingGrad = ctx.createLinearGradient(-4, 2, tipX + 3, tipY);
  if (wingLift < 0) {
    // Upstroke: bright sunlit white plumage with soft slate-indigo trailing edge
    wingGrad.addColorStop(0, 'rgba(255, 255, 255, 0.99)');
    wingGrad.addColorStop(0.68, 'rgba(244, 249, 255, 0.97)');
    wingGrad.addColorStop(0.88, 'rgba(182, 198, 220, 0.92)');
    wingGrad.addColorStop(1, 'rgba(104, 122, 150, 0.86)');
  } else {
    // Downstroke: cooler sky-reflected underwing shadow so cranes stay clearly visible over bright clouds!
    wingGrad.addColorStop(0, 'rgba(246, 250, 255, 0.97)');
    wingGrad.addColorStop(0.55, 'rgba(202, 218, 236, 0.94)');
    wingGrad.addColorStop(0.85, 'rgba(142, 162, 190, 0.90)');
    wingGrad.addColorStop(1, 'rgba(86, 104, 134, 0.86)');
  }
  ctx.fillStyle = wingGrad;
  ctx.fill();

  // Crisp subtle ink-wash outline along trailing primary feathers (Oriental painting detail)
  ctx.strokeStyle = 'rgba(108, 126, 154, 0.42)';
  ctx.lineWidth = 0.9;
  ctx.beginPath();
  ctx.moveTo(tipX - 2, tipY - 1.5);
  ctx.quadraticCurveTo(tipX + 5.5, tipY + 1.0, tipX + 3.5, tipY + 5.0);
  ctx.quadraticCurveTo(8, innerBend * 0.55 + 6.2, 8.5, 2.5);
  ctx.stroke();

  ctx.restore();
  ctx.restore();
}

function drawDistantBirdFrame(
  ctx: CanvasRenderingContext2D,
  cx: number,
  cy: number,
  phase01: number
): void {
  const theta = phase01 * Math.PI * 2;
  const wingY = -Math.sin(theta) * 9.5;
  const farWingY = -Math.sin(theta + 0.3) * 8.0;

  ctx.save();
  ctx.translate(cx, cy + Math.sin(theta) * 0.8 * SPRITE_VECTOR_SCALE);
  ctx.scale(SPRITE_VECTOR_SCALE, SPRITE_VECTOR_SCALE);

  // Soft muted ink-indigo mountain-mist bird silhouette (facing left)
  ctx.fillStyle = 'rgba(72, 84, 114, 0.82)';
  ctx.beginPath();
  ctx.moveTo(-12, 0);
  ctx.quadraticCurveTo(-5, -2.2, 3, -1.0);
  ctx.lineTo(11, 0.8);
  ctx.quadraticCurveTo(2, 2.6, -6, 1.5);
  ctx.closePath();
  ctx.fill();

  // Wing strokes
  ctx.strokeStyle = 'rgba(66, 78, 108, 0.86)';
  ctx.lineWidth = 2.4;
  ctx.lineCap = 'round';
  ctx.lineJoin = 'round';

  // Far wing
  ctx.beginPath();
  ctx.moveTo(-1, -0.5);
  ctx.quadraticCurveTo(4, farWingY * 0.65 - 2, 10, farWingY - 1);
  ctx.stroke();

  // Near wing
  ctx.beginPath();
  ctx.moveTo(-2, 0);
  ctx.quadraticCurveTo(-4, wingY * 0.65, 6, wingY);
  ctx.stroke();

  ctx.restore();
}

/**
 * Creates the 4K-ready 16x2 offscreen sprite atlas canvas (4096 x 448 px).
 */
export function createBirdSpriteAtlas(): HTMLCanvasElement {
  const canvas = document.createElement('canvas');
  canvas.width = SPRITE_COLS * SPRITE_CELL_W;
  canvas.height = SPRITE_ROWS * SPRITE_CELL_H;
  const ctx = canvas.getContext('2d');
  if (!ctx) return canvas;

  ctx.clearRect(0, 0, canvas.width, canvas.height);

  for (let col = 0; col < SPRITE_COLS; col++) {
    const phase01 = col / SPRITE_COLS;
    const cx = col * SPRITE_CELL_W + SPRITE_CELL_W * 0.5;
    // Row 0: White Oriental cranes
    drawCraneFrame(ctx, cx, SPRITE_CELL_H * 0.5, phase01);
    // Row 1: Distant ink-wash birds
    drawDistantBirdFrame(ctx, cx, SPRITE_CELL_H * 1.5, phase01);
  }

  return canvas;
}

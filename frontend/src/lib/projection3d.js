/**
 * Tiny 3D helpers for the canvas charts and the map background.
 *
 * Instead of shipping three.js (~600 KB) for a few dozen boxes, the scenes are
 * drawn on a 2D canvas: rotate points with a yaw/pitch camera, project them
 * with perspective, and paint convex faces back to front.
 *
 * World axes: x to the right, y up, z towards the viewer.
 */

const DEG = Math.PI / 180;

/**
 * Builds a camera. yaw turns around the vertical axis, pitch tilts the scene
 * towards the viewer (positive = looking down). Angles are in degrees.
 */
export function makeCamera({ yaw = 0, pitch = 0, distance = 6, fov = 34, width, height, zoom = 1, offsetX = 0, offsetY = 0 }) {
  const cy = Math.cos(yaw * DEG);
  const sy = Math.sin(yaw * DEG);
  const cp = Math.cos(pitch * DEG);
  const sp = Math.sin(pitch * DEG);
  const focal = ((height / 2) / Math.tan((fov * DEG) / 2)) * zoom;
  return { cy, sy, cp, sp, distance, focal, cx: width / 2 + offsetX, cyScreen: height / 2 + offsetY };
}

/** World point -> camera space (rotation only). */
export function toView(cam, x, y, z) {
  // Yaw around y.
  const x1 = x * cam.cy + z * cam.sy;
  const z1 = -x * cam.sy + z * cam.cy;
  // Pitch around x: positive pitch brings the top of the scene towards the viewer.
  const y2 = y * cam.cp - z1 * cam.sp;
  const z2 = y * cam.sp + z1 * cam.cp;
  return [x1, y2, z2];
}

/**
 * Projects a world point to screen pixels. depth grows with distance from the
 * camera, so sorting by depth descending paints far things first.
 */
export function project(cam, x, y, z) {
  const [vx, vy, vz] = toView(cam, x, y, z);
  const depth = cam.distance - vz;
  const k = cam.focal / Math.max(depth, 0.001);
  return { x: cam.cx + vx * k, y: cam.cyScreen - vy * k, depth };
}

/**
 * The visible faces of an axis-aligned box, each with its projected polygon,
 * a shade factor (1 = facing the light) and the face name.
 */
const FACES = [
  { name: 'top', n: [0, 1, 0], v: (b) => [[b.x0, b.y1, b.z0], [b.x1, b.y1, b.z0], [b.x1, b.y1, b.z1], [b.x0, b.y1, b.z1]] },
  { name: 'front', n: [0, 0, 1], v: (b) => [[b.x0, b.y0, b.z1], [b.x1, b.y0, b.z1], [b.x1, b.y1, b.z1], [b.x0, b.y1, b.z1]] },
  { name: 'back', n: [0, 0, -1], v: (b) => [[b.x1, b.y0, b.z0], [b.x0, b.y0, b.z0], [b.x0, b.y1, b.z0], [b.x1, b.y1, b.z0]] },
  { name: 'right', n: [1, 0, 0], v: (b) => [[b.x1, b.y0, b.z1], [b.x1, b.y0, b.z0], [b.x1, b.y1, b.z0], [b.x1, b.y1, b.z1]] },
  { name: 'left', n: [-1, 0, 0], v: (b) => [[b.x0, b.y0, b.z0], [b.x0, b.y0, b.z1], [b.x0, b.y1, b.z1], [b.x0, b.y1, b.z0]] },
];

// Light from the upper left, slightly in front (camera space).
const LIGHT = normalize([-0.45, 0.8, 0.55]);

function normalize([x, y, z]) {
  const l = Math.hypot(x, y, z) || 1;
  return [x / l, y / l, z / l];
}

export function boxFaces(cam, box) {
  const faces = [];
  const cxw = (box.x0 + box.x1) / 2;
  const cyw = (box.y0 + box.y1) / 2;
  const czw = (box.z0 + box.z1) / 2;
  for (const f of FACES) {
    // Face centre in camera space, and the vector from it to the camera.
    const fc = [cxw + (f.n[0] * (box.x1 - box.x0)) / 2, cyw + (f.n[1] * (box.y1 - box.y0)) / 2, czw + (f.n[2] * (box.z1 - box.z0)) / 2];
    const [vx, vy, vz] = toView(cam, fc[0], fc[1], fc[2]);
    const n = toView(cam, f.n[0], f.n[1], f.n[2]);
    const facing = n[0] * -vx + n[1] * -vy + n[2] * (cam.distance - vz);
    if (facing <= 0) continue;
    const lit = Math.max(0, n[0] * LIGHT[0] + n[1] * LIGHT[1] + n[2] * LIGHT[2]);
    faces.push({ name: f.name, shade: 0.55 + 0.45 * lit, points: f.v(box).map((p) => project(cam, p[0], p[1], p[2])) });
  }
  return faces;
}

/** Depth of a box's centre, for back-to-front sorting. */
export function boxDepth(cam, box) {
  return project(cam, (box.x0 + box.x1) / 2, (box.y0 + box.y1) / 2, (box.z0 + box.z1) / 2).depth;
}

/** Even-odd point-in-polygon test on projected points. */
export function pointInPolygon(px, py, pts) {
  let inside = false;
  for (let i = 0, j = pts.length - 1; i < pts.length; j = i++) {
    const a = pts[i];
    const b = pts[j];
    if ((a.y > py) !== (b.y > py) && px < ((b.x - a.x) * (py - a.y)) / (b.y - a.y) + a.x) inside = !inside;
  }
  return inside;
}

/** '#338ced' -> [51, 140, 237] */
export function hexToRgb(hex) {
  const h = hex.replace('#', '');
  const v = parseInt(h.length === 3 ? h.split('').map((c) => c + c).join('') : h, 16);
  return [(v >> 16) & 255, (v >> 8) & 255, v & 255];
}

/** Multiplies a colour by a shade factor, optionally mixing towards white. */
export function shadeRgb([r, g, b], shade, lift = 0, alpha = 1) {
  const m = (c) => Math.round(Math.min(255, c * shade + (255 - c * shade) * lift));
  return `rgba(${m(r)}, ${m(g)}, ${m(b)}, ${alpha})`;
}

/**
 * Round axis ticks with about `count` intervals and as little headroom as
 * possible: niceTicks(41) -> [0, 10, 20, 30, 40, 50].
 */
export function niceTicks(max, count = 4) {
  if (!(max > 0)) return [0, 1];
  const mag = 10 ** Math.floor(Math.log10(max / count));
  let best = null;
  for (const s of [1, 2, 2.5, 5, 10, 20]) {
    const step = s * mag;
    const n = Math.ceil(max / step - 1e-9);
    const score = Math.abs(n - count) + (n * step - max) / max;
    if (!best || score < best.score) best = { step, n, score };
  }
  return Array.from({ length: best.n + 1 }, (_, i) => Math.round(i * best.step * 1000) / 1000);
}

export const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));

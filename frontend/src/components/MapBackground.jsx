import { useEffect, useRef } from 'react';
import { makeCamera, project } from '../lib/projection3d';
import { decodeWorldDots, LINKS, REGIONS, regionIndexForJob } from '../lib/regions';
import { prefersReducedMotion } from '../lib/motion';

/**
 * The background behind the glass: a dotted world map lying on a tilted
 * plane, cloud regions joined by arcs, and light pulses travelling between
 * them. A live (or demo) failure sends a pulse in its category colour to the
 * job's region.
 *
 * It follows the cursor: the plane tilts towards it, dots under it light up
 * and part like a lens, nearby arcs and regions glow, and a click on empty
 * background sends a shockwave through the dots and pulses out of the
 * nearest region.
 *
 * Plain 2D canvas, capped at ~30 fps, paused when the tab is hidden, and drawn
 * once without animation for reduced motion.
 */

const MAP_W = 4; // world units for 360° of longitude
const MAP_D = 2; // and 180° of latitude
const LAT_CENTRE = 12; // the dots span 78°N..56°S

const toPlane = (lon, lat) => [(lon / 180) * (MAP_W / 2), -((lat - LAT_CENTRE) / 90) * (MAP_D / 2)];

const DOT_RGB = '127, 156, 255';
const ARC_RGB = '159, 194, 255';
const PULSE_BLUE = '#9fc2ff';
const PULSE_MINT = '#9ff0d3';
const HOT_RGB = '178, 206, 255';
// Clicks on these are the UI's, not the map's.
const NOT_MAP = '.glass, button, a, input, select, textarea, label, [role="dialog"], .toasts, p, h1, h2, h3, li, td, th';

function arcPath(a, b) {
  const [ax, az] = toPlane(REGIONS[a].lon, REGIONS[a].lat);
  const [bx, bz] = toPlane(REGIONS[b].lon, REGIONS[b].lat);
  const dist = Math.hypot(bx - ax, bz - az);
  const h = 0.08 + dist * 0.22;
  const pts = [];
  for (let i = 0; i <= 32; i++) {
    const t = i / 32;
    pts.push([ax + (bx - ax) * t, Math.sin(Math.PI * t) * h, az + (bz - az) * t]);
  }
  return pts;
}

function glowSprite(color, size = 48) {
  const c = document.createElement('canvas');
  c.width = c.height = size;
  const g = c.getContext('2d');
  const grad = g.createRadialGradient(size / 2, size / 2, 0, size / 2, size / 2, size / 2);
  grad.addColorStop(0, color);
  grad.addColorStop(0.25, `${color}88`);
  grad.addColorStop(1, `${color}00`);
  g.fillStyle = grad;
  g.fillRect(0, 0, size, size);
  return c;
}

export default function MapBackground() {
  const canvasRef = useRef(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    const ctx = canvas.getContext('2d');
    const reduced = prefersReducedMotion();
    const dots = decodeWorldDots().map(([lon, lat]) => toPlane(lon, lat));
    const arcs = LINKS.map(([a, b]) => ({ a, b, pts: arcPath(a, b) }));
    const nodes = REGIONS.map((r) => toPlane(r.lon, r.lat));
    const sprites = new Map();
    const sprite = (color) => {
      if (!sprites.has(color)) sprites.set(color, glowSprite(color));
      return sprites.get(color);
    };

    let W = 0;
    let H = 0;
    let dpr = 1;
    let raf = 0;
    let lastFrame = 0;
    let lastSpawn = 0;
    let running = false;
    const view = { yaw: -4, pitch: 52, targetYaw: -4, targetPitch: 52 };
    const lean = { yaw: 0, pitch: 0 }; // from the cursor
    let scrollPitch = 0;
    const pointer = { x: -9999, y: -9999, active: false, k: 0 };
    const pulses = [];
    const rings = [];
    const waves = []; // click shockwaves, in screen space
    let nodeScreen = [];
    // While nothing moves, the dots are drawn once into this layer and reused.
    const layer = document.createElement('canvas');
    const lctx = layer.getContext('2d');
    let layerValid = false;

    const resize = () => {
      W = window.innerWidth;
      H = window.innerHeight;
      dpr = Math.min(window.devicePixelRatio || 1, 1.5);
      canvas.width = Math.round(W * dpr);
      canvas.height = Math.round(H * dpr);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      layer.width = canvas.width;
      layer.height = canvas.height;
      layerValid = false;
      draw(performance.now());
    };

    const camera = () => {
      const distance = 4.4;
      const base = makeCamera({ yaw: 0, pitch: 0, distance, width: W, height: H });
      // Fit the map to the wider of the viewport sides, slightly overscanned.
      const want = Math.max(W, H * 1.35) * 1.18;
      const zoom = (want * distance) / (MAP_W * base.focal);
      return makeCamera({ yaw: view.yaw, pitch: view.pitch, distance, width: W, height: H, zoom, offsetY: H * 0.06 });
    };

    const spawn = (now, linkIndex, color = PULSE_BLUE, forward = Math.random() < 0.5, ring = false) => {
      pulses.push({ arc: arcs[linkIndex], t0: now, dur: 2200 + Math.random() * 1400, color, forward, ring });
    };

    function paintDots(g, cam, liveWaves, pk, R) {
      // Land dots, dimmer with distance. Four alpha buckets keep it to four fills.
      const buckets = [[], [], [], []];
      const size = W < 720 ? 1.3 : 1.6;
      let dMin = Infinity;
      let dMax = -Infinity;
      const projected = new Array(dots.length);
      for (let i = 0; i < dots.length; i++) {
        const p = project(cam, dots[i][0], 0, dots[i][1]);
        projected[i] = p;
        if (p.depth < dMin) dMin = p.depth;
        if (p.depth > dMax) dMax = p.depth;
      }
      const span = dMax - dMin || 1;

      const hot = [[], [], [], []];
      const R2 = R * R;
      for (const p of projected) {
        if (p.x < -12 || p.x > W + 12 || p.y < -12 || p.y > H + 12) continue;
        let f = 0;
        if (pk > 0.01) {
          const dx = p.x - pointer.x;
          const dy = p.y - pointer.y;
          const d2 = dx * dx + dy * dy;
          if (d2 < R2) {
            const d = Math.sqrt(d2);
            let k = 1 - d / R;
            k = k * k * (3 - 2 * k) * pk;
            f = k;
            // Part around the cursor like a lens.
            if (d > 0.5) {
              p.x += (dx / d) * k * 11;
              p.y += (dy / d) * k * 11;
            }
          }
        }
        for (const w of liveWaves) {
          const band = 1 - Math.abs(Math.hypot(p.x - w.x, p.y - w.y) - w.r) / 26;
          if (band > 0) f = Math.max(f, band * w.fade);
        }
        if (f > 0.05) hot[Math.min(3, Math.floor(f * 4))].push(p);
        else buckets[Math.min(3, Math.floor(((dMax - p.depth) / span) * 4))].push(p);
      }
      const alphas = [0.1, 0.16, 0.23, 0.3];
      buckets.forEach((list, i) => {
        g.fillStyle = `rgba(${DOT_RGB}, ${alphas[i]})`;
        g.beginPath();
        for (const p of list) g.rect(p.x - size / 2, p.y - size / 2, size, size);
        g.fill();
      });
      hot.forEach((list, i) => {
        if (!list.length) return;
        const s = size + 0.5 + i * 0.45;
        g.fillStyle = `rgba(${HOT_RGB}, ${0.34 + i * 0.19})`;
        g.beginPath();
        for (const p of list) g.rect(p.x - s / 2, p.y - s / 2, s, s);
        g.fill();
      });
    }

    function draw(now) {
      ctx.clearRect(0, 0, W, H);
      const cam = camera();

      const pk = pointer.k;
      const R = Math.max(130, Math.min(210, W * 0.16));

      // Soft light under the cursor.
      if (pk > 0.01) {
        const g = ctx.createRadialGradient(pointer.x, pointer.y, 0, pointer.x, pointer.y, R * 1.4);
        g.addColorStop(0, `rgba(${DOT_RGB}, ${0.13 * pk})`);
        g.addColorStop(1, `rgba(${DOT_RGB}, 0)`);
        ctx.fillStyle = g;
        ctx.fillRect(pointer.x - R * 1.4, pointer.y - R * 1.4, R * 2.8, R * 2.8);
      }

      const liveWaves = [];
      for (let i = waves.length - 1; i >= 0; i--) {
        // Clicks are stamped with performance.now(), which can be a little ahead of the frame time.
        const t = Math.max(0, (now - waves[i].t0) / 1300);
        if (t >= 1) {
          waves.splice(i, 1);
          continue;
        }
        liveWaves.push({ x: waves[i].x, y: waves[i].y, r: (1 - (1 - t) ** 2) * Math.max(W, H) * 0.5, fade: 1 - t });
      }

      const settled = view.yaw === view.targetYaw && view.pitch === view.targetPitch;
      if (pk <= 0.01 && !liveWaves.length && settled) {
        if (!layerValid) {
          lctx.setTransform(dpr, 0, 0, dpr, 0, 0);
          lctx.clearRect(0, 0, W, H);
          paintDots(lctx, cam, [], 0, R);
          layerValid = true;
        }
        ctx.drawImage(layer, 0, 0, W, H);
      } else {
        layerValid = false;
        paintDots(ctx, cam, liveWaves, pk, R);
      }
      for (const w of liveWaves) {
        ctx.strokeStyle = `rgba(${HOT_RGB}, ${0.22 * w.fade})`;
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.arc(w.x, w.y, w.r, 0, Math.PI * 2);
        ctx.stroke();
      }

      // Arcs between regions.
      ctx.lineWidth = 1;
      ctx.strokeStyle = `rgba(${ARC_RGB}, 0.16)`;
      ctx.beginPath();
      for (const arc of arcs) {
        arc.screen = arc.pts.map(([x, y, z]) => project(cam, x, y, z));
        arc.screen.forEach((p, i) => (i ? ctx.lineTo(p.x, p.y) : ctx.moveTo(p.x, p.y)));
      }
      ctx.stroke();
      if (pk > 0.01) {
        const reach = R * 1.1;
        for (const arc of arcs) {
          let m = Infinity;
          for (const q of arc.screen) m = Math.min(m, Math.hypot(q.x - pointer.x, q.y - pointer.y));
          if (m >= reach) continue;
          const a = (1 - m / reach) * pk;
          ctx.strokeStyle = `rgba(${HOT_RGB}, ${0.12 + a * 0.5})`;
          ctx.lineWidth = 1 + a * 0.8;
          ctx.beginPath();
          arc.screen.forEach((q, i) => (i ? ctx.lineTo(q.x, q.y) : ctx.moveTo(q.x, q.y)));
          ctx.stroke();
        }
      }

      // Travelling pulses: a bright head with a fading tail.
      for (let i = pulses.length - 1; i >= 0; i--) {
        const pulse = pulses[i];
        const t = Math.max(0, (now - pulse.t0) / pulse.dur);
        if (t >= 1) {
          if (pulse.ring) rings.push({ node: pulse.forward ? pulse.arc.b : pulse.arc.a, t0: now, color: pulse.color });
          pulses.splice(i, 1);
          continue;
        }
        const pts = pulse.forward ? pulse.arc.screen : [...pulse.arc.screen].reverse();
        const headF = t * (pts.length - 1);
        const tail = 7;
        ctx.lineCap = 'round';
        for (let k = 0; k < tail; k++) {
          const f0 = headF - k - 1;
          const f1 = headF - k;
          if (f1 <= 0) break;
          const p0 = pointAt(pts, Math.max(0, f0));
          const p1 = pointAt(pts, f1);
          ctx.strokeStyle = hexAlpha(pulse.color, 0.85 * (1 - k / tail));
          ctx.lineWidth = 2 - k * 0.2;
          ctx.beginPath();
          ctx.moveTo(p0.x, p0.y);
          ctx.lineTo(p1.x, p1.y);
          ctx.stroke();
        }
        const head = pointAt(pts, headF);
        ctx.drawImage(sprite(pulse.color), head.x - 9, head.y - 9, 18, 18);
      }

      // Region nodes and arrival rings.
      nodeScreen = nodes.map(([x, z]) => project(cam, x, 0, z));
      nodeScreen.forEach((p, i) => {
        const breathe = reduced ? 0 : Math.sin(now / 900 + i) * 0.5 + 0.5;
        const near = pk > 0.01 ? Math.max(0, 1 - Math.hypot(p.x - pointer.x, p.y - pointer.y) / (R * 1.2)) * pk : 0;
        const s = 14 + breathe * 4 + near * 22;
        ctx.globalAlpha = Math.min(1, 0.75 + near * 0.25);
        ctx.drawImage(sprite(PULSE_BLUE), p.x - s / 2, p.y - s / 2, s, s);
        ctx.globalAlpha = 1;
        ctx.fillStyle = '#dfe8ff';
        ctx.beginPath();
        ctx.arc(p.x, p.y, 1.8, 0, Math.PI * 2);
        ctx.fill();
      });
      for (let i = rings.length - 1; i >= 0; i--) {
        const ring = rings[i];
        const t = Math.max(0, (now - ring.t0) / 1400);
        if (t >= 1) {
          rings.splice(i, 1);
          continue;
        }
        const [x, z] = nodes[ring.node];
        const p = project(cam, x, 0, z);
        ctx.strokeStyle = hexAlpha(ring.color, 0.9 * (1 - t));
        ctx.lineWidth = 1.5;
        ctx.beginPath();
        ctx.ellipse(p.x, p.y, 4 + t * 26, (4 + t * 26) * 0.55, 0, 0, Math.PI * 2);
        ctx.stroke();
      }
    }

    const tick = (now) => {
      raf = requestAnimationFrame(tick);
      if (now - lastFrame < 33) return; // ~30 fps is plenty for a background
      lastFrame = now;
      view.targetYaw = -4 + lean.yaw;
      view.targetPitch = 52 + scrollPitch + lean.pitch;
      view.yaw += (view.targetYaw - view.yaw) * 0.08;
      view.pitch += (view.targetPitch - view.pitch) * 0.08;
      if (Math.abs(view.targetYaw - view.yaw) < 0.01) view.yaw = view.targetYaw;
      if (Math.abs(view.targetPitch - view.pitch) < 0.01) view.pitch = view.targetPitch;
      pointer.k += ((pointer.active ? 1 : 0) - pointer.k) * 0.14;
      if (now - lastSpawn > 1300) {
        lastSpawn = now;
        spawn(now, Math.floor(Math.random() * arcs.length));
      }
      draw(now);
    };

    const start = () => {
      if (running || reduced || document.hidden) return;
      running = true;
      lastFrame = 0;
      raf = requestAnimationFrame(tick);
    };
    const stop = () => {
      running = false;
      cancelAnimationFrame(raf);
    };

    const onPointer = (e) => {
      if (e.pointerType === 'touch') return;
      pointer.x = e.clientX;
      pointer.y = e.clientY;
      pointer.active = true;
      // The plane leans towards the cursor: about ±11° of yaw, ±6° of pitch.
      lean.yaw = (e.clientX / W - 0.5) * 22;
      lean.pitch = (e.clientY / H - 0.5) * 12;
    };
    const onLeave = (e) => {
      if (e.relatedTarget) return;
      pointer.active = false;
      lean.yaw = 0;
      lean.pitch = 0;
    };
    const onScroll = () => {
      // A slight change of angle while scrolling adds depth.
      scrollPitch = -Math.min(6, window.scrollY / 260);
    };
    // A click on empty background: a shockwave, and pulses out of the nearest region.
    const onDown = (e) => {
      if (e.button !== 0 || e.target.closest?.(NOT_MAP)) return;
      const now = performance.now();
      waves.push({ x: e.clientX, y: e.clientY, t0: now });
      let best = -1;
      let bestD = Infinity;
      nodeScreen.forEach((q, i) => {
        const d = Math.hypot(q.x - e.clientX, q.y - e.clientY);
        if (d < bestD) {
          bestD = d;
          best = i;
        }
      });
      LINKS.forEach(([a, b], i) => {
        if (a === best || b === best) spawn(now, i, PULSE_MINT, a === best, true);
      });
    };
    const onVisibility = () => (document.hidden ? stop() : start());
    // A failure somewhere: pulse along a link into the job's region.
    const onPulse = (e) => {
      const { job, color = '#ffc38a' } = e.detail || {};
      const target = regionIndexForJob(job ?? Math.random());
      const candidates = LINKS.map((l, i) => [l, i]).filter(([l]) => l.includes(target));
      if (!candidates.length) return;
      const [link, index] = candidates[Math.floor(Math.random() * candidates.length)];
      spawn(performance.now(), index, color, link[1] === target, true);
      if (reduced) draw(performance.now());
    };

    resize();
    window.addEventListener('resize', resize);
    window.addEventListener('fixora:pulse', onPulse);
    document.addEventListener('visibilitychange', onVisibility);
    if (!reduced) {
      window.addEventListener('pointermove', onPointer, { passive: true });
      window.addEventListener('pointerdown', onDown, { passive: true });
      document.addEventListener('pointerout', onLeave, { passive: true });
      window.addEventListener('scroll', onScroll, { passive: true });
    }
    // Start after the page has painted so the map never delays the first render.
    const idle = window.requestIdleCallback || ((fn) => setTimeout(fn, 200));
    const idleId = idle(start);

    return () => {
      stop();
      (window.cancelIdleCallback || clearTimeout)(idleId);
      window.removeEventListener('resize', resize);
      window.removeEventListener('fixora:pulse', onPulse);
      document.removeEventListener('visibilitychange', onVisibility);
      window.removeEventListener('pointermove', onPointer);
      window.removeEventListener('pointerdown', onDown);
      document.removeEventListener('pointerout', onLeave);
      window.removeEventListener('scroll', onScroll);
    };
  }, []);

  return <canvas ref={canvasRef} className="map-bg" aria-hidden="true" />;
}

function pointAt(pts, f) {
  const i = Math.max(0, Math.min(pts.length - 2, Math.floor(f)));
  const t = f - i;
  const a = pts[i];
  const b = pts[i + 1];
  return { x: a.x + (b.x - a.x) * t, y: a.y + (b.y - a.y) * t };
}

function hexAlpha(hex, alpha) {
  const v = parseInt(hex.slice(1), 16);
  return `rgba(${(v >> 16) & 255}, ${(v >> 8) & 255}, ${v & 255}, ${alpha.toFixed(3)})`;
}

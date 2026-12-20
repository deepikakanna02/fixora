import { forwardRef, useCallback, useEffect, useId, useImperativeHandle, useRef, useState } from 'react';
import gsap from 'gsap';
import { Move3d, RotateCcw } from 'lucide-react';
import { boxDepth, boxFaces, clamp, hexToRgb, makeCamera, pointInPolygon, project, shadeRgb } from '../../lib/projection3d';
import { EASE, hasFinePointer, prefersReducedMotion } from '../../lib/motion';

const FONT = '"Geist Variable", system-ui, sans-serif';

/**
 * A canvas that draws a 3D scene of boxes, lines and labels and makes it
 * interactive:
 * - drag to rotate (with inertia), and a slight lean towards the cursor
 * - hover or keyboard focus shows a tooltip and lets the scene emphasise marks
 * - click / Enter selects a mark; Escape clears
 *
 * The chart supplies scene(state) -> { boxes, lines, labels, animating } and
 * re-renders through the imperative invalidate() while its own tweens run.
 */
const Chart3D = forwardRef(function Chart3D(
  {
    height = 300,
    ariaLabel,
    view,
    yawRange = [-60, 60],
    pitchRange = [8, 62],
    scene,
    tooltip,
    describe,
    focusIds = [],
    focusStride = 0,
    onSelect,
    onEnter,
    keyHint = 'Left and right arrows move between marks. Enter filters by the mark. Drag to rotate.',
  },
  ref,
) {
  const wrapRef = useRef(null);
  const canvasRef = useRef(null);
  const sceneRef = useRef(scene);
  const viewRef = useRef(view);
  const propsRef = useRef({});
  sceneRef.current = scene;
  viewRef.current = view;
  propsRef.current = { focusIds, focusStride, onSelect, describe, onEnter };

  const st = useRef({
    yaw: view.yaw,
    pitch: view.pitch,
    parYaw: 0,
    parTarget: 0,
    w: 0,
    h: height,
    dpr: 1,
    polys: [],
    anchors: new Map(),
    hoverId: null,
    focusId: null,
    drag: null,
    vel: 0,
    raf: 0,
  });

  const [tip, setTip] = useState(null); // { id, x, y }
  const [live, setLive] = useState('');
  const [rotated, setRotated] = useState(false);
  const [hinted, setHinted] = useState(false);
  const hintId = useId();

  const draw = useCallback((now) => {
    const s = st.current;
    const canvas = canvasRef.current;
    if (!canvas || !s.w) return false;
    const ctx = canvas.getContext('2d');
    ctx.setTransform(s.dpr, 0, 0, s.dpr, 0, 0);
    ctx.clearRect(0, 0, s.w, s.h);
    const v = viewRef.current;
    // fitWidth: scale so that many world units fill most of the canvas width.
    const base = s.h / 2 / Math.tan(((v.fov ?? 34) * Math.PI) / 360);
    const fitted = v.fitWidth ? ((v.fitFrac ?? 0.86) * s.w * v.distance) / (v.fitWidth * base) : 1;
    const zoom = Math.min(v.maxZoom ?? Infinity, fitted * (v.zoom ?? 1));
    const cam = makeCamera({ ...v, zoom, yaw: s.yaw + s.parYaw, pitch: s.pitch, width: s.w, height: s.h });
    const { boxes = [], lines = [], labels = [], animating = false } =
      sceneRef.current({ activeId: s.hoverId ?? s.focusId, now, width: s.w }) || {};

    for (const l of lines) {
      const a = project(cam, ...l.from);
      const b = project(cam, ...l.to);
      ctx.strokeStyle = l.color;
      ctx.lineWidth = l.width ?? 1;
      ctx.beginPath();
      ctx.moveTo(a.x, a.y);
      ctx.lineTo(b.x, b.y);
      ctx.stroke();
    }

    const order = boxes
      .filter((b) => b.y1 - b.y0 > 0.0005)
      .map((b) => ({ b, d: boxDepth(cam, b) }))
      .sort((a, b) => b.d - a.d);
    const polys = [];
    const anchors = new Map();
    for (const { b } of order) {
      const rgb = b.rgb || (b.rgb = hexToRgb(b.color));
      for (const f of boxFaces(cam, b)) {
        const lift = (b.lift || 0) + (f.name === 'top' ? 0.1 : 0);
        ctx.fillStyle = shadeRgb(rgb, f.shade, lift, b.alpha ?? 1);
        ctx.beginPath();
        f.points.forEach((p, i) => (i ? ctx.lineTo(p.x, p.y) : ctx.moveTo(p.x, p.y)));
        ctx.closePath();
        ctx.fill();
        if (b.id != null) polys.push({ id: b.id, pts: f.points });
      }
      if (b.id != null) anchors.set(b.id, project(cam, (b.x0 + b.x1) / 2, b.y1, (b.z0 + b.z1) / 2));
    }
    s.polys = polys;
    s.anchors = anchors;

    // Labels; within a group a label that would overlap the previous one is skipped.
    const placed = new Map();
    for (const lb of labels) {
      const p = project(cam, ...lb.at);
      ctx.font = `${lb.weight || 500} ${lb.size || 11}px ${FONT}`;
      const text = lb.text;
      const width = ctx.measureText(text).width;
      const align = lb.align || 'center';
      const x = p.x + (lb.dx || 0);
      const y = p.y + (lb.dy || 0);
      const left = align === 'center' ? x - width / 2 : align === 'right' ? x - width : x;
      if (lb.group) {
        const prev = placed.get(lb.group) || [];
        if (prev.some((r) => left < r.right + 6 && left + width > r.left - 6 && Math.abs(y - r.y) < 12)) continue;
        prev.push({ left, right: left + width, y });
        placed.set(lb.group, prev);
      }
      ctx.fillStyle = lb.color || 'rgba(198, 203, 230, 0.92)';
      ctx.textAlign = align;
      ctx.textBaseline = lb.baseline || 'middle';
      ctx.fillText(text, x, y);
    }
    return animating;
  }, []);

  const schedule = useCallback(() => {
    const s = st.current;
    if (s.raf) return;
    s.raf = requestAnimationFrame(function frame(now) {
      s.raf = 0;
      let again = false;
      if (!s.drag && Math.abs(s.vel) > 0.05) {
        s.yaw = clamp(s.yaw + s.vel, ...yawRangeRef.current);
        s.vel *= 0.9;
        again = true;
      }
      if (Math.abs(s.parTarget - s.parYaw) > 0.02) {
        s.parYaw += (s.parTarget - s.parYaw) * 0.14;
        again = true;
      }
      if (draw(now)) again = true;
      if (again) schedule();
    });
  }, [draw]);

  const yawRangeRef = useRef(yawRange);
  const pitchRangeRef = useRef(pitchRange);
  yawRangeRef.current = yawRange;
  pitchRangeRef.current = pitchRange;

  const resetView = useCallback(() => {
    const s = st.current;
    s.vel = 0;
    const v = viewRef.current;
    if (prefersReducedMotion()) {
      s.yaw = v.yaw;
      s.pitch = v.pitch;
      schedule();
    } else {
      gsap.to(s, { yaw: v.yaw, pitch: v.pitch, duration: 0.6, ease: EASE, onUpdate: schedule });
    }
    setRotated(false);
  }, [schedule]);

  useImperativeHandle(ref, () => ({ invalidate: schedule, resetView }), [schedule, resetView]);

  // Redraw after every React render (data, selection, hidden series changed).
  useEffect(() => {
    schedule();
  });

  // Size the canvas to its box.
  useEffect(() => {
    const wrap = wrapRef.current;
    const canvas = canvasRef.current;
    const s = st.current;
    const fit = () => {
      s.w = wrap.clientWidth;
      s.h = height;
      s.dpr = Math.min(window.devicePixelRatio || 1, 2);
      canvas.width = Math.round(s.w * s.dpr);
      canvas.height = Math.round(s.h * s.dpr);
      canvas.style.width = `${s.w}px`;
      canvas.style.height = `${s.h}px`;
      schedule();
    };
    fit();
    const ro = new ResizeObserver(fit);
    ro.observe(wrap);
    document.fonts?.ready.then(schedule);
    return () => {
      ro.disconnect();
      cancelAnimationFrame(s.raf);
      s.raf = 0;
    };
  }, [height, schedule]);

  // First time in view: the camera swings in and the chart plays its entrance.
  useEffect(() => {
    const wrap = wrapRef.current;
    const s = st.current;
    const enter = () => {
      if (!prefersReducedMotion()) {
        gsap.fromTo(s, { yaw: viewRef.current.yaw - 16 }, { yaw: viewRef.current.yaw, duration: 1.3, ease: EASE, onUpdate: schedule });
      }
      propsRef.current.onEnter?.();
    };
    if (!('IntersectionObserver' in window)) {
      enter();
      return undefined;
    }
    const io = new IntersectionObserver((entries) => {
      if (!entries.some((e) => e.isIntersecting)) return;
      io.disconnect();
      enter();
    }, { threshold: 0.3 });
    io.observe(wrap);
    return () => io.disconnect();
  }, [schedule]);

  const hitTest = (x, y) => {
    const polys = st.current.polys;
    for (let i = polys.length - 1; i >= 0; i--) if (pointInPolygon(x, y, polys[i].pts)) return polys[i].id;
    return null;
  };

  const local = (e) => {
    const r = canvasRef.current.getBoundingClientRect();
    return { x: e.clientX - r.left, y: e.clientY - r.top };
  };

  const onPointerDown = (e) => {
    if (e.button !== 0) return;
    const s = st.current;
    s.drag = { x: e.clientX, y: e.clientY, yaw: s.yaw, pitch: s.pitch, lastX: e.clientX, lastT: performance.now(), moved: false };
    s.vel = 0;
    gsap.killTweensOf(s);
  };

  const onPointerMove = (e) => {
    const s = st.current;
    const { x, y } = local(e);
    if (s.drag) {
      const dx = e.clientX - s.drag.x;
      const dy = e.clientY - s.drag.y;
      if (!s.drag.moved && Math.hypot(dx, dy) > 4) {
        s.drag.moved = true;
        canvasRef.current.setPointerCapture?.(e.pointerId);
        setTip(null);
        setHinted(true);
      }
      if (s.drag.moved) {
        const now = performance.now();
        s.yaw = clamp(s.drag.yaw + dx * 0.4, ...yawRange);
        s.pitch = clamp(s.drag.pitch + dy * 0.25, ...pitchRange);
        s.vel = ((e.clientX - s.drag.lastX) * 0.4) / Math.max(1, (now - s.drag.lastT) / 16);
        s.drag.lastX = e.clientX;
        s.drag.lastT = now;
        setRotated(true);
        schedule();
        return;
      }
    }
    if (hasFinePointer() && !prefersReducedMotion()) {
      s.parTarget = (x / s.w - 0.5) * 6;
    }
    const id = hitTest(x, y);
    if (id !== s.hoverId) {
      s.hoverId = id;
      canvasRef.current.style.cursor = id != null && propsRef.current.onSelect ? 'pointer' : 'grab';
    }
    setTip(id != null ? { id, x, y } : null);
    schedule();
  };

  const onPointerUp = (e) => {
    const s = st.current;
    const drag = s.drag;
    s.drag = null;
    canvasRef.current.releasePointerCapture?.(e.pointerId);
    if (drag && !drag.moved) {
      const { x, y } = local(e);
      const id = hitTest(x, y);
      propsRef.current.onSelect?.(id);
    } else if (prefersReducedMotion()) {
      s.vel = 0;
    }
    schedule();
  };

  const onPointerLeave = () => {
    const s = st.current;
    if (s.drag) return;
    s.hoverId = null;
    s.parTarget = 0;
    setTip(null);
    schedule();
  };

  const moveFocus = (delta) => {
    const s = st.current;
    const ids = propsRef.current.focusIds;
    if (!ids.length) return;
    const i = ids.indexOf(s.focusId);
    const next = ids[i < 0 ? 0 : (i + delta + ids.length) % ids.length];
    s.focusId = next;
    setLive(propsRef.current.describe?.(next) || '');
    schedule();
    // Place the tooltip on the mark once it has been drawn.
    requestAnimationFrame(() => {
      const a = st.current.anchors.get(next);
      if (a) setTip({ id: next, x: a.x, y: a.y });
    });
  };

  const onKeyDown = (e) => {
    const s = st.current;
    const stride = propsRef.current.focusStride;
    if (e.key === 'ArrowRight') moveFocus(1);
    else if (e.key === 'ArrowLeft') moveFocus(-1);
    else if (stride && e.key === 'ArrowUp') moveFocus(stride);
    else if (stride && e.key === 'ArrowDown') moveFocus(-stride);
    else if ((e.key === 'Enter' || e.key === ' ') && s.focusId != null) propsRef.current.onSelect?.(s.focusId);
    else if (e.key === 'Escape') {
      s.focusId = null;
      setTip(null);
      propsRef.current.onSelect?.(null);
      schedule();
    } else return;
    e.preventDefault();
  };

  const onBlur = () => {
    st.current.focusId = null;
    if (st.current.hoverId == null) setTip(null);
    schedule();
  };

  const tipContent = tip && tooltip ? tooltip(tip.id) : null;
  const w = st.current.w || 0;
  const tipX = clamp(tip?.x ?? 0, 96, Math.max(96, w - 96));

  return (
    <div className="chart3d" style={{ height }}>
      <div
        ref={wrapRef}
        className="chart3d-stage"
        role="group"
        tabIndex={0}
        aria-label={ariaLabel}
        aria-describedby={hintId}
        onKeyDown={onKeyDown}
        onBlur={onBlur}
      >
        <canvas
          ref={canvasRef}
          aria-hidden="true"
          onPointerDown={onPointerDown}
          onPointerMove={onPointerMove}
          onPointerUp={onPointerUp}
          onPointerCancel={onPointerUp}
          onPointerLeave={onPointerLeave}
          style={{ touchAction: 'pan-y', cursor: 'grab' }}
        />
        {tipContent && (
          <div className="chart-tip" style={{ left: tipX, top: tip.y }} role="presentation">
            {tipContent}
          </div>
        )}
      </div>
      <span id={hintId} className="sr-only">{keyHint}</span>
      <span className="sr-only" aria-live="polite">{live}</span>
      <div className="chart3d-hud">
        <span className={`chart3d-hint ${hinted ? 'is-gone' : ''}`} aria-hidden="true">
          <Move3d size={14} strokeWidth={1.75} /> Drag to rotate
        </span>
        <button type="button" className={`chip-btn ${rotated ? 'is-shown' : ''}`} onClick={resetView} tabIndex={rotated ? 0 : -1} aria-hidden={!rotated}>
          <RotateCcw size={14} strokeWidth={1.75} /> Reset view
        </button>
      </div>
    </div>
  );
});

export default Chart3D;

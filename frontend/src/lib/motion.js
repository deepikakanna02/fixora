/**
 * Motion helpers shared by every animated component.
 *
 * One curve for the whole app (strong ease-out, never ease-in on UI), short
 * durations, hover effects only for a real mouse, and everything collapses to
 * plain state changes when the OS asks for reduced motion.
 */
import { useEffect, useRef, useState } from 'react';

export const EASE = 'power3.out';
export const DUR = { press: 0.12, hover: 0.18, state: 0.24, enter: 0.5, count: 1.1 };

const query = (q) => typeof window !== 'undefined' && window.matchMedia?.(q).matches;

export const prefersReducedMotion = () => Boolean(query('(prefers-reduced-motion: reduce)'));
export const hasFinePointer = () => Boolean(query('(hover: hover) and (pointer: fine)'));

export function useReducedMotion() {
  const [reduced, setReduced] = useState(prefersReducedMotion);
  useEffect(() => {
    const mq = window.matchMedia?.('(prefers-reduced-motion: reduce)');
    if (!mq) return undefined;
    const onChange = () => setReduced(mq.matches);
    mq.addEventListener('change', onChange);
    return () => mq.removeEventListener('change', onChange);
  }, []);
  return reduced;
}

/**
 * Glass tilt: the card leans towards the cursor, a specular highlight follows
 * it, and the shadow moves the other way like a real light source.
 * Only for a fine pointer and when motion is allowed; otherwise just the
 * highlight position is updated.
 */
export function useTilt({ max = 5, lift = 3 } = {}) {
  const ref = useRef(null);
  useEffect(() => {
    const el = ref.current;
    if (!el) return undefined;
    const tilt = hasFinePointer() && !prefersReducedMotion();
    let frame = 0;
    let last = null;

    const apply = () => {
      frame = 0;
      if (!last) return;
      const { px, py } = last;
      el.style.setProperty('--mx', `${(px + 0.5) * 100}%`);
      el.style.setProperty('--my', `${(py + 0.5) * 100}%`);
      if (tilt) {
        el.style.setProperty('--rx', `${(-py * max).toFixed(2)}deg`);
        el.style.setProperty('--ry', `${(px * max).toFixed(2)}deg`);
        el.style.setProperty('--lift', `${-lift}px`);
        el.style.setProperty('--sx', `${(-px * 22).toFixed(1)}px`);
        el.style.setProperty('--sy', `${(24 - py * 14).toFixed(1)}px`);
      }
    };
    const onMove = (e) => {
      const r = el.getBoundingClientRect();
      last = { px: (e.clientX - r.left) / r.width - 0.5, py: (e.clientY - r.top) / r.height - 0.5 };
      el.classList.add('is-tracking');
      if (!frame) frame = requestAnimationFrame(apply);
    };
    const onLeave = () => {
      last = null;
      el.classList.remove('is-tracking');
      for (const v of ['--rx', '--ry', '--lift', '--sx', '--sy']) el.style.removeProperty(v);
    };
    el.addEventListener('pointermove', onMove);
    el.addEventListener('pointerleave', onLeave);
    return () => {
      cancelAnimationFrame(frame);
      el.removeEventListener('pointermove', onMove);
      el.removeEventListener('pointerleave', onLeave);
    };
  }, [max, lift]);
  return ref;
}

/**
 * Magnetic button: drifts a few pixels towards the cursor while hovered.
 */
export function useMagnetic(strength = 0.18) {
  const ref = useRef(null);
  useEffect(() => {
    const el = ref.current;
    if (!el || !hasFinePointer() || prefersReducedMotion()) return undefined;
    // Follows the cursor with a quick ease-out; springs back with a slight overshoot.
    el.style.transition = 'transform 240ms cubic-bezier(0.23, 1, 0.32, 1)';
    const onMove = (e) => {
      const r = el.getBoundingClientRect();
      const x = (e.clientX - r.left - r.width / 2) * strength;
      const y = (e.clientY - r.top - r.height / 2) * strength;
      el.style.transition = 'transform 240ms cubic-bezier(0.23, 1, 0.32, 1)';
      el.style.transform = `translate(${x.toFixed(2)}px, ${y.toFixed(2)}px)`;
    };
    const onLeave = () => {
      el.style.transition = 'transform 520ms cubic-bezier(0.34, 1.56, 0.64, 1)';
      el.style.transform = '';
    };
    el.addEventListener('pointermove', onMove);
    el.addEventListener('pointerleave', onLeave);
    return () => {
      el.removeEventListener('pointermove', onMove);
      el.removeEventListener('pointerleave', onLeave);
      el.style.transform = '';
    };
  }, [strength]);
  return ref;
}

/**
 * Tweens a number from `from` to `to` over `ms` with an ease-out, calling
 * onUpdate each frame. Returns { kill }.
 */
export function tween(from, to, ms, onUpdate) {
  const t0 = performance.now();
  let raf = requestAnimationFrame(function step(now) {
    const t = Math.min(1, (now - t0) / ms);
    onUpdate(from + (to - from) * (1 - (1 - t) ** 3));
    if (t < 1) raf = requestAnimationFrame(step);
  });
  return { kill: () => cancelAnimationFrame(raf) };
}

/** Calls back once when the element first scrolls into view. */
export function useInView(callback, { threshold = 0.25 } = {}) {
  const ref = useRef(null);
  const cb = useRef(callback);
  cb.current = callback;
  useEffect(() => {
    const el = ref.current;
    if (!el) return undefined;
    if (!('IntersectionObserver' in window)) {
      cb.current();
      return undefined;
    }
    const io = new IntersectionObserver((entries) => {
      if (entries.some((e) => e.isIntersecting)) {
        io.disconnect();
        cb.current();
      }
    }, { threshold });
    io.observe(el);
    return () => io.disconnect();
  }, [threshold]);
  return ref;
}

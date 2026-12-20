import { useEffect, useRef } from 'react';
import { DUR, prefersReducedMotion, tween } from '../lib/motion';

/**
 * A number that counts up the first time it is seen, then tweens from its old
 * value whenever it changes (a live update) with a brief glow so the change
 * is noticed.
 */
export default function CountUp({ value, format = (v) => Math.round(v).toLocaleString(), className = '' }) {
  const ref = useRef(null);
  const state = useRef({ shown: 0, seen: false, tween: null, value });
  state.current.value = value;

  useEffect(() => {
    const el = ref.current;
    const s = state.current;
    if (!el) return undefined;
    const target = Number(value) || 0;

    const run = (from) => {
      s.tween?.kill();
      if (prefersReducedMotion()) {
        s.shown = target;
        el.textContent = format(target);
        return;
      }
      s.tween = tween(from, target, DUR.count * 1000, (v) => {
        s.shown = v;
        el.textContent = format(v);
      });
    };

    if (s.seen) {
      if (target !== s.shown) {
        run(s.shown);
        el.classList.remove('is-bumped');
        // Restart the glow animation.
        void el.offsetWidth;
        el.classList.add('is-bumped');
      }
      return undefined;
    }

    el.textContent = format(0);
    if (!('IntersectionObserver' in window)) {
      s.seen = true;
      run(0);
      return undefined;
    }
    const io = new IntersectionObserver((entries) => {
      if (!entries.some((e) => e.isIntersecting)) return;
      io.disconnect();
      s.seen = true;
      run(0);
    }, { threshold: 0.4 });
    io.observe(el);
    return () => io.disconnect();
    // format is a render-time helper; re-running on its identity would restart the tween.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [value]);

  useEffect(() => () => state.current.tween?.kill(), []);

  return (
    <span ref={ref} className={`count-up ${className}`}>
      {format(prefersReducedMotion() ? value : 0)}
    </span>
  );
}

import { useEffect, useMemo, useRef } from 'react';
import gsap from 'gsap';
import Chart3D from './Chart3D';
import { niceTicks } from '../../lib/projection3d';
import { CATEGORY_LABELS, categoryColor } from '../../lib/categories';
import { EASE, prefersReducedMotion } from '../../lib/motion';

const BAR_COLOR = '#338ced'; // one series, so one colour for every bar
const H = 2.9; // world height of the top tick
const GRID = 'rgba(198, 203, 230, 0.12)';
const AXIS = 'rgba(198, 203, 230, 0.28)';
const MARGIN = 1; // room left of the first column for the tick labels

/**
 * Failures per category as 3D columns. Hovering lifts a column and dims the
 * rest; clicking filters the table to that category.
 */
export default function CategoryBars3D({ data, selected, onSelect }) {
  const chart = useRef(null);
  const anim = useRef({ grow: prefersReducedMotion() ? 1 : 0, emphasis: {} });

  const rows = useMemo(() => data.filter((d) => d.count > 0), [data]);
  const ticks = useMemo(() => niceTicks(Math.max(1, ...rows.map((r) => r.count)), 4), [rows]);
  const top = ticks[ticks.length - 1];
  const max = Math.max(0, ...rows.map((r) => r.count));
  const hasData = rows.length > 0;

  const scene = ({ activeId }) => {
    const n = rows.length;
    const pitch = 1.05;
    const half = (n * pitch) / 2;
    const zBack = -0.9;
    const left = -half - MARGIN;
    const a = anim.current;
    let animating = false;

    const lines = [];
    // Floor edge and back-wall gridlines with tick labels.
    lines.push({ from: [left, 0, 0.6], to: [half, 0, 0.6], color: AXIS });
    lines.push({ from: [left, 0, zBack], to: [left, 0, 0.6], color: GRID });
    lines.push({ from: [half, 0, zBack], to: [half, 0, 0.6], color: GRID });
    const labels = [];
    for (const t of ticks) {
      const y = (t / top) * H;
      lines.push({ from: [left, y, zBack], to: [half, y, zBack], color: t === 0 ? AXIS : GRID });
      labels.push({ at: [left, y, zBack], text: t.toLocaleString(), align: 'right', dx: -8, size: 10.5, color: 'rgba(198, 203, 230, 0.7)' });
    }

    const boxes = rows.map((r, i) => {
      const x = -half + pitch * (i + 0.5);
      const id = r.category;
      const target = activeId === id ? 1 : 0;
      const cur = a.emphasis[id] ?? 0;
      const next = cur + (target - cur) * 0.25;
      a.emphasis[id] = Math.abs(next - target) < 0.01 ? target : next;
      if (a.emphasis[id] !== target) animating = true;
      const e = a.emphasis[id];
      const dimmed = (activeId != null && activeId !== id) || (selected && selected !== id && activeId == null);
      const h = Math.max(0.0001, (r.count / top) * H * a.grow) * (1 + e * 0.05);
      return {
        id,
        x0: x - 0.31,
        x1: x + 0.31,
        z0: -0.31,
        z1: 0.31,
        y0: 0,
        y1: h,
        color: BAR_COLOR,
        lift: 0.08 + e * 0.22,
        alpha: dimmed ? 0.38 : 1,
      };
    });

    rows.forEach((r, i) => {
      const x = -half + pitch * (i + 0.5);
      // Names sit under their own column, alternating between two rows so all of them fit.
      labels.push({ at: [x, 0, 0.31], text: CATEGORY_LABELS[r.category], dy: i % 2 ? 33 : 14, size: 11, group: `names-${i % 2}`, color: 'rgba(230, 234, 250, 0.9)' });
      const showValue = r.category === activeId || r.category === selected || (activeId == null && r.count === max);
      if (showValue) {
        labels.push({ at: [x, (r.count / top) * H * a.grow, 0], text: r.count.toLocaleString(), dy: -14, size: 12, weight: 600, color: '#f3f5ff' });
      }
    });

    return { boxes, lines, labels, animating };
  };

  // The entrance plays once the chart is in view and has something to show.
  const entrance = useRef({ seen: false, played: false });
  const play = () => {
    const e = entrance.current;
    if (e.played || !e.seen || !hasData) return;
    e.played = true;
    if (prefersReducedMotion()) return;
    gsap.fromTo(anim.current, { grow: 0 }, { grow: 1, duration: 1.1, ease: EASE, delay: 0.1, onUpdate: () => chart.current?.invalidate() });
  };
  const onEnter = () => {
    entrance.current.seen = true;
    play();
  };
  useEffect(play);

  const total = rows.reduce((s, r) => s + r.count, 0);

  return (
    <Chart3D
      ref={chart}
      height={300}
      ariaLabel={`Failures by category, 3D column chart. ${rows.map((r) => `${CATEGORY_LABELS[r.category]} ${r.count}`).join(', ')}.`}
      view={{ yaw: -18, pitch: 22, distance: 15, fov: 30, fitWidth: rows.length * 1.05 + 1.4 + MARGIN, maxZoom: 1.9, offsetY: 18 }}
      yawRange={[-60, 60]}
      pitchRange={[6, 55]}
      scene={scene}
      onEnter={onEnter}
      focusIds={rows.map((r) => r.category)}
      onSelect={(id) => onSelect?.(id && id === selected ? null : id)}
      describe={(id) => {
        const r = rows.find((x) => x.category === id);
        return r ? `${CATEGORY_LABELS[id]}: ${r.count} failures, ${Math.round((r.count / total) * 100)}% of total` : '';
      }}
      keyHint="Left and right arrows move between columns. Enter filters the table by that category. Drag to rotate."
      tooltip={(id) => {
        const r = rows.find((x) => x.category === id);
        if (!r) return null;
        return (
          <>
            <div className="tip-value">{r.count.toLocaleString()} <span>failures</span></div>
            <div className="tip-label"><i style={{ background: categoryColor(id) }} />{CATEGORY_LABELS[id]}</div>
            <div className="tip-foot">{Math.round((r.count / total) * 100)}% of all · {id === selected ? 'click to clear' : 'click to filter'}</div>
          </>
        );
      }}
    />
  );
}

import { useEffect, useMemo, useRef, useState } from 'react';
import gsap from 'gsap';
import Chart3D from './Chart3D';
import { niceTicks } from '../../lib/projection3d';
import { CATEGORY_COLORS, CATEGORY_LABELS, OTHER_COLOR } from '../../lib/categories';
import { EASE, prefersReducedMotion } from '../../lib/motion';

const H = 3.3;
const MARGIN = 1.7; // room left of the first day for the tick labels
const DX = 0.42; // spacing between days
const DZ = 0.9; // spacing between category rows
const GRID = 'rgba(198, 203, 230, 0.12)';
const AXIS = 'rgba(198, 203, 230, 0.28)';
const TOP_N = 4;

const fmtDay = (iso, opts) => new Date(`${iso}T12:00:00Z`).toLocaleDateString('en-US', { timeZone: 'UTC', ...opts });

/**
 * Daily failures for the last 30 days as a 3D skyline: one row per category
 * (the four most common plus "Other"), one column per day. Hovering a column
 * lights up that whole day and lists every category in the tooltip. The
 * legend hides or shows rows; clicking a column filters by its category.
 */
export default function TrendSkyline3D({ trend, selected, onSelect }) {
  const chart = useRef(null);
  const anim = useRef({ grow: prefersReducedMotion() ? 1 : 0, show: {}, emphasis: {} });
  const [hidden, setHidden] = useState(() => new Set());
  const [legendHover, setLegendHover] = useState(null);

  const { series, days, top } = useMemo(() => {
    const totals = new Map();
    for (const d of trend) for (const [c, n] of Object.entries(d.categories || {})) totals.set(c, (totals.get(c) || 0) + n);
    const ranked = [...totals].sort((a, b) => b[1] - a[1]);
    const keep = ranked.slice(0, TOP_N).map(([c]) => c);
    const list = keep.map((c) => ({ key: c, label: CATEGORY_LABELS[c] || c, color: CATEGORY_COLORS[c] || OTHER_COLOR, total: totals.get(c) }));
    const otherTotal = ranked.slice(TOP_N).reduce((s, [, n]) => s + n, 0);
    if (otherTotal > 0) list.push({ key: 'OTHER', label: 'Other', color: OTHER_COLOR, total: otherTotal });
    // Biggest row at the back so it never hides the smaller ones.
    list.sort((a, b) => a.total - b.total);
    const dayRows = trend.map((d) => {
      const values = {};
      for (const s of list) {
        values[s.key] = s.key === 'OTHER'
          ? Object.entries(d.categories || {}).filter(([c]) => !keep.includes(c)).reduce((sum, [, n]) => sum + n, 0)
          : d.categories?.[s.key] || 0;
      }
      return { date: d.date, total: d.count, values };
    });
    const max = Math.max(1, ...dayRows.flatMap((d) => Object.values(d.values)));
    return { series: list, days: dayRows, top: niceTicks(max, 3) };
  }, [trend]);

  // Legend and tooltip order: biggest named category first, "Other" always last.
  const listed = useMemo(() => [...series].reverse().sort((a, b) => (a.key === 'OTHER') - (b.key === 'OTHER')), [series]);
  const topTick = top[top.length - 1];
  const hasData = days.some((d) => d.total > 0);
  const nDays = days.length;
  const nRows = series.length;
  const xStart = (-(nDays - 1) * DX) / 2;
  const zFront = ((nRows - 1) * DZ) / 2;

  const scene = ({ activeId, width }) => {
    // On narrow cards the legend alone names the rows; end labels would not fit.
    const rowLabels = width >= 560;
    const a = anim.current;
    let animating = false;
    const activeDay = activeId ? Number(activeId.split(':')[0]) : null;
    const lerp = (store, key, target, speed = 0.2) => {
      const cur = store[key] ?? target;
      const next = cur + (target - cur) * speed;
      store[key] = Math.abs(next - target) < 0.01 ? target : next;
      if (store[key] !== target) animating = true;
      return store[key];
    };

    const xEnd = xStart + (nDays - 1) * DX;
    const zBack = -zFront - DZ / 2;
    const lines = [];
    const labels = [];
    for (const t of top) {
      const y = (t / topTick) * H;
      lines.push({ from: [xStart - MARGIN, y, zBack], to: [xEnd + DX, y, zBack], color: t === 0 ? AXIS : GRID });
      labels.push({ at: [xStart - MARGIN, y, zBack], text: t.toLocaleString(), align: 'right', dx: -8, size: 10.5, color: 'rgba(198, 203, 230, 0.7)' });
    }
    lines.push({ from: [xStart - MARGIN, 0, zFront + DZ / 2], to: [xEnd + DX, 0, zFront + DZ / 2], color: AXIS });

    const boxes = [];
    series.forEach((s, si) => {
      const z = zFront - si * DZ;
      const show = lerp(a.show, s.key, hidden.has(s.key) ? 0 : 1, 0.18);
      const em = lerp(a.emphasis, s.key, legendHover && legendHover !== s.key ? 0 : 1, 0.25);
      lines.push({ from: [xStart - DX / 2, 0, z], to: [xEnd + DX / 2, 0, z], color: GRID });
      if (rowLabels) labels.push({ at: [xEnd + DX, 0, z], text: s.label, align: 'left', dx: 8, size: 11, color: hidden.has(s.key) ? 'rgba(198,203,230,0.35)' : 'rgba(230, 234, 250, 0.9)' });
      days.forEach((d, di) => {
        const v = d.values[s.key];
        if (!v) return;
        const x = xStart + di * DX;
        const id = `${di}:${s.key}`;
        const inDay = activeDay === di;
        const dimmed = (activeDay != null && !inDay) || em < 0.5 || (selected && selected !== s.key && activeDay == null);
        boxes.push({
          id,
          x0: x - 0.15,
          x1: x + 0.15,
          z0: z - 0.18,
          z1: z + 0.18,
          y0: 0,
          y1: (v / topTick) * H * a.grow * show,
          color: s.color,
          lift: inDay ? 0.25 : 0.04,
          alpha: show < 0.02 ? 0 : dimmed ? 0.32 : 1,
        });
      });
    });

    days.forEach((d, di) => {
      if ((nDays - 1 - di) % 7 !== 0) return;
      labels.push({ at: [xStart + di * DX, 0, zFront + DZ / 2], text: fmtDay(d.date, { month: 'short', day: 'numeric' }), dy: 13, size: 10.5, group: 'dates', color: 'rgba(198, 203, 230, 0.75)' });
    });

    return { boxes: boxes.filter((b) => b.alpha > 0), lines, labels, animating };
  };

  // The entrance plays once the chart is in view and has something to show.
  const entrance = useRef({ seen: false, played: false });
  const play = () => {
    const e = entrance.current;
    if (e.played || !e.seen || !hasData) return;
    e.played = true;
    if (prefersReducedMotion()) return;
    gsap.fromTo(anim.current, { grow: 0 }, { grow: 1, duration: 1.3, ease: EASE, delay: 0.15, onUpdate: () => chart.current?.invalidate() });
  };
  const onEnter = () => {
    entrance.current.seen = true;
    play();
  };
  useEffect(play);

  const toggle = (key) => {
    setHidden((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else if (next.size < series.length - 1) next.add(key); // keep at least one row
      return next;
    });
  };

  const focusIds = series.flatMap((s) => days.map((d, di) => (d.values[s.key] ? `${di}:${s.key}` : null)).filter(Boolean));

  return (
    <>
      <div className="legend" role="group" aria-label="Show or hide categories">
        {listed.map((s) => (
          <button
            key={s.key}
            type="button"
            className="legend-item"
            aria-pressed={!hidden.has(s.key)}
            onClick={() => toggle(s.key)}
            onPointerEnter={() => setLegendHover(s.key)}
            onPointerLeave={() => setLegendHover(null)}
            onFocus={() => setLegendHover(s.key)}
            onBlur={() => setLegendHover(null)}
          >
            <i style={{ background: s.color }} />
            {s.label}
            <span className="legend-count">{s.total}</span>
          </button>
        ))}
      </div>
      <Chart3D
        ref={chart}
        height={320}
        ariaLabel={`Daily failures for the last ${nDays} days by category, 3D skyline chart.`}
        view={{ yaw: -20, pitch: 30, distance: 24, fov: 30, fitWidth: nDays * DX + 3.6 + MARGIN, fitFrac: 0.84, maxZoom: 2.2, offsetY: 22 }}
        yawRange={[-70, 70]}
        pitchRange={[8, 70]}
        scene={scene}
        onEnter={onEnter}
        focusIds={focusIds}
        focusStride={0}
        onSelect={(id) => {
          if (!id) return onSelect?.(null);
          const key = id.split(':')[1];
          if (key === 'OTHER') return undefined;
          return onSelect?.(key === selected ? null : key);
        }}
        describe={(id) => {
          const [di, key] = id.split(':');
          const d = days[Number(di)];
          const s = series.find((x) => x.key === key);
          return d && s ? `${fmtDay(d.date, { weekday: 'short', month: 'short', day: 'numeric' })}, ${s.label}: ${d.values[key]} of ${d.total} failures` : '';
        }}
        keyHint="Left and right arrows move through days and categories. Enter filters the table by the category. Drag to rotate."
        tooltip={(id) => {
          const [di, key] = id.split(':');
          const d = days[Number(di)];
          if (!d) return null;
          return (
            <>
              <div className="tip-head">{fmtDay(d.date, { weekday: 'short', month: 'short', day: 'numeric' })}</div>
              {listed.filter((s) => !hidden.has(s.key)).map((s) => (
                <div key={s.key} className={`tip-row ${s.key === key ? 'is-active' : ''}`}>
                  <b>{d.values[s.key]}</b>
                  <span><i className="tip-line" style={{ background: s.color }} />{s.label}</span>
                </div>
              ))}
              <div className="tip-foot">{d.total} failures that day</div>
            </>
          );
        }}
      />
    </>
  );
}

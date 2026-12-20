/**
 * Small shared UI pieces: the glass card, chart card, category chip and
 * confidence meter.
 */
import { forwardRef, useState } from 'react';
import { Table2, Box } from 'lucide-react';
import { useTilt } from '../lib/motion';
import { categoryColor, categoryLabel } from '../lib/categories';

/** A liquid-glass panel. tilt=false keeps the highlight but not the lean (used for charts you drag). */
export function GlassCard({ as: Tag = 'section', tilt = true, className = '', children, ...rest }) {
  const ref = useTilt(tilt ? { max: 4, lift: 3 } : { max: 0, lift: 0 });
  return (
    <Tag ref={ref} className={`glass ${tilt ? 'glass--tilt' : ''} ${className}`} {...rest}>
      {children}
    </Tag>
  );
}

/**
 * A card for a chart, with a switch between the 3D view and a plain table of
 * the same numbers (the accessible twin of every chart).
 */
export function ChartCard({ title, subtitle, table, children, className = '', id }) {
  const [asTable, setAsTable] = useState(false);
  return (
    <GlassCard tilt={false} className={`chart-card ${className}`} aria-labelledby={`${id}-title`}>
      <header className="card-head">
        <div>
          <h2 id={`${id}-title`} className="card-title">{title}</h2>
          {subtitle && <p className="card-sub">{subtitle}</p>}
        </div>
        <div className="seg" role="group" aria-label="Chart view">
          <button type="button" aria-pressed={!asTable} onClick={() => setAsTable(false)}>
            <Box size={14} strokeWidth={1.75} aria-hidden="true" /> 3D
          </button>
          <button type="button" aria-pressed={asTable} onClick={() => setAsTable(true)}>
            <Table2 size={14} strokeWidth={1.75} aria-hidden="true" /> Table
          </button>
        </div>
      </header>
      <div className="chart-body" key={asTable ? 'table' : 'chart'}>
        {asTable ? <div className="table-view">{table}</div> : children}
      </div>
    </GlassCard>
  );
}

export function CategoryChip({ category, size = 'md' }) {
  return (
    <span className={`cat-chip cat-chip--${size}`}>
      <i style={{ background: categoryColor(category) }} aria-hidden="true" />
      {categoryLabel(category)}
    </span>
  );
}

/** Confidence as a short bar plus the number; under 70% is flagged for review. */
export function ConfidenceMeter({ value }) {
  if (value == null || Number.isNaN(Number(value))) return <span className="muted" aria-label="No confidence">—</span>;
  const pct = Math.round(Number(value) * 100);
  const low = pct < 70;
  return (
    <span className={`meter ${low ? 'is-low' : ''}`} title={low ? 'Low confidence: worth a human check' : undefined}>
      <span className="meter-track" aria-hidden="true">
        <span className="meter-fill" style={{ '--w': `${pct}%` }} />
      </span>
      <span className="meter-num">{pct}%</span>
      {low && <span className="sr-only">, needs review</span>}
    </span>
  );
}

export const IconButton = forwardRef(function IconButton({ label, children, className = '', ...rest }, ref) {
  return (
    <button ref={ref} type="button" className={`icon-btn ${className}`} aria-label={label} {...rest}>
      {children}
    </button>
  );
});

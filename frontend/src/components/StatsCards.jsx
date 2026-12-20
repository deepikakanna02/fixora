import { Activity, Gauge, Coins, Repeat } from 'lucide-react';
import CountUp from './CountUp';
import { GlassCard } from './ui';
import { categoryLabel } from '../lib/categories';

/**
 * Four headline numbers. Each tile leans towards the cursor; numbers count up
 * on first view and tween (with a glow) when a live update changes them.
 */
export default function StatsCards({ stats, loading = false }) {
  const { analysed30d, today, avgConfidence, needsReview, sampleSize, monthCost, perAnalysis, topCategory, topCount, escalated } = stats;
  const tiles = [
    {
      key: 'analysed',
      icon: Activity,
      label: 'Failures analysed, 30 days',
      value: <CountUp value={analysed30d} />,
      foot: `${today} today`,
    },
    {
      key: 'confidence',
      icon: Gauge,
      label: `Average confidence, last ${sampleSize}`,
      value: <CountUp value={avgConfidence * 100} format={(v) => `${Math.round(v)}%`} />,
      foot: needsReview ? `${needsReview} below 70%, worth a check` : 'None below 70%',
    },
    {
      key: 'cost',
      icon: Coins,
      label: 'LLM cost this month',
      value: <CountUp value={monthCost} format={(v) => `$${v.toFixed(v < 1 ? 3 : 2)}`} />,
      foot: `$${perAnalysis.toFixed(4)} per analysis · ${escalated}% escalated to Sonnet`,
    },
    {
      key: 'top',
      icon: Repeat,
      label: 'Top recurring cause',
      value: <span className="kpi-word">{topCategory ? categoryLabel(topCategory) : 'None yet'}</span>,
      foot: topCategory ? `${topCount} times in 30 days` : 'No failures recorded',
    },
  ];

  return (
    <div className="kpis">
      {tiles.map(({ key, icon: Icon, label, value, foot }, i) => (
        <GlassCard key={key} as="article" className="kpi" style={{ '--i': i }}>
          <div className="kpi-top">
            <span className="kpi-label">{label}</span>
            <Icon className="kpi-icon" size={18} strokeWidth={1.75} aria-hidden="true" />
          </div>
          <div className="kpi-value">{loading ? <span className="skeleton skeleton--value" /> : value}</div>
          <div className="kpi-foot">{loading ? <span className="skeleton skeleton--line" /> : foot}</div>
        </GlassCard>
      ))}
    </div>
  );
}

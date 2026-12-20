import { ArrowUpRight, Repeat } from 'lucide-react';
import { GlassCard, CategoryChip } from './ui';
import { timeAgo } from '../lib/categories';

/**
 * Causes that keep coming back: failures grouped by the normalised primary
 * error line. One bar per cause, length = count (a single series, one colour).
 * Clicking a cause filters the history to it.
 */
export default function RecurringCauses({ items, loading, selected, onSelect }) {
  const max = Math.max(1, ...items.map((r) => r.count));

  return (
    <GlassCard tilt={false} className="recurring-card" aria-labelledby="recurring-title">
      <div className="card-head">
        <div>
          <h2 id="recurring-title" className="card-title">Recurring causes</h2>
          <p className="card-sub">The same error line in more than one failure, last 30 days · click one to see every occurrence</p>
        </div>
        <Repeat size={18} strokeWidth={1.75} className="card-icon" aria-hidden="true" />
      </div>

      {loading ? (
        <ul className="recurring-list" aria-hidden="true">
          {[0, 1, 2].map((i) => (
            <li key={i} className="recurring-skeleton"><span className="skeleton skeleton--line" /><span className="skeleton skeleton--chip" /></li>
          ))}
        </ul>
      ) : items.length === 0 ? (
        <p className="empty-note">No cause has repeated in the last 30 days.</p>
      ) : (
        <ul className="recurring-list">
          {items.map((r) => {
            const active = selected === r.signature;
            return (
              <li key={r.signature}>
                <button
                  type="button"
                  className={`recurring-row ${active ? 'is-active' : ''}`}
                  aria-pressed={active}
                  onClick={() => onSelect(active ? null : r)}
                >
                  <span className="recurring-count tnum" aria-label={`${r.count} times`}>
                    {r.count}<span className="recurring-x" aria-hidden="true">×</span>
                  </span>
                  <span className="recurring-main">
                    <span className="recurring-sig mono">{r.signature_text || r.signature}</span>
                    <span className="recurring-bar" aria-hidden="true"><span style={{ width: `${(r.count / max) * 100}%` }} /></span>
                    <span className="recurring-meta">
                      {r.category ? <CategoryChip category={r.category} size="sm" /> : <span className="not-analysed">not analysed</span>}
                      <span>{r.jobs.length} {r.jobs.length === 1 ? 'job' : 'jobs'}</span>
                      <span aria-hidden="true">·</span>
                      <span>last {timeAgo(r.last_seen).replace(/^about /, '')}</span>
                    </span>
                  </span>
                  <ArrowUpRight size={16} strokeWidth={1.75} className="recurring-go" aria-hidden="true" />
                </button>
              </li>
            );
          })}
        </ul>
      )}
    </GlassCard>
  );
}

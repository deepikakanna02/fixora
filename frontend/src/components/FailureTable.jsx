import { useEffect, useState } from 'react';
import { ArrowUpRight, ChevronLeft, ChevronRight, Search, X } from 'lucide-react';
import { CATEGORIES, CATEGORY_LABELS, timeAgo } from '../lib/categories';
import { CategoryChip, ConfidenceMeter, GlassCard } from './ui';

export function modelName(model) {
  if (!model) return '—';
  if (model === 'cache') return 'Cached';
  const m = /claude-(\w+)-(\d+)-(\d+)/.exec(model);
  return m ? `${m[1][0].toUpperCase()}${m[1].slice(1)} ${m[2]}.${m[3]}` : model;
}

/**
 * The filter row: it scopes the history table and highlights the matching
 * category in both charts. Search is debounced.
 */
export function FilterBar({ search, onSearch, category, onCategory, signature, onClearSignature, total }) {
  const [text, setText] = useState(search);
  useEffect(() => setText(search), [search]);
  useEffect(() => {
    if (text === search) return undefined;
    const t = setTimeout(() => onSearch(text.trim()), 250);
    return () => clearTimeout(t);
  }, [text, search, onSearch]);

  return (
    <div className="filters" role="search">
      <label className="field field--search">
        <Search size={16} strokeWidth={1.75} aria-hidden="true" />
        <span className="sr-only">Search by job name</span>
        <input type="search" placeholder="Search jobs, e.g. api/payments" value={text} onChange={(e) => setText(e.target.value)} />
      </label>
      <label className="field field--select">
        <span className="sr-only">Category</span>
        <select value={category} onChange={(e) => onCategory(e.target.value)}>
          <option value="">All categories</option>
          {CATEGORIES.map((c) => <option key={c} value={c}>{CATEGORY_LABELS[c]}</option>)}
        </select>
      </label>
      {category && (
        <button type="button" className="filter-chip" onClick={() => onCategory('')}>
          <CategoryChip category={category} size="sm" />
          <X size={14} strokeWidth={2} aria-hidden="true" />
          <span className="sr-only">Clear category filter</span>
        </button>
      )}
      {signature && (
        <button type="button" className="filter-chip filter-chip--sig" onClick={onClearSignature} title={signature.text}>
          <span className="filter-chip-label">Cause:</span>
          <span className="mono filter-chip-sig">{signature.text || signature.id}</span>
          <X size={14} strokeWidth={2} aria-hidden="true" />
          <span className="sr-only">Clear recurring cause filter</span>
        </button>
      )}
      <span className="filters-count" aria-live="polite">{total.toLocaleString()} {total === 1 ? 'failure' : 'failures'}</span>
    </div>
  );
}

export default function FailureTable({ items, total, page, pageSize, onPage, onOpen, newIds, refreshing, replayKey, loading = false, skeletonRows = 10 }) {
  const pages = Math.max(1, Math.ceil(total / pageSize));

  return (
    <GlassCard tilt={false} className="table-card" aria-label="Failure history">
      {loading ? (
        <div className="table-skeleton" aria-hidden="true">
          {Array.from({ length: skeletonRows }, (_, i) => (
            <div key={i} className="table-skeleton-row"><span className="skeleton skeleton--line" /><span className="skeleton skeleton--chip" /><span className="skeleton skeleton--line" /></div>
          ))}
        </div>
      ) : items.length === 0 ? (
        <div className="empty">
          <p className="empty-title">No failures match these filters</p>
          <p className="empty-sub">Clear the search or pick another category.</p>
        </div>
      ) : (
        <div className="table-scroll">
          <table className={`history ${refreshing ? 'is-refreshing' : ''}`}>
            <thead>
              <tr>
                <th scope="col">Job</th>
                <th scope="col">Category</th>
                <th scope="col" className="col-cause">Root cause</th>
                <th scope="col">Confidence</th>
                <th scope="col" className="col-model">Model</th>
                <th scope="col">When</th>
                <th scope="col"><span className="sr-only">Open</span></th>
              </tr>
            </thead>
            <tbody key={replayKey}>
              {items.map((f, i) => (
                <tr
                  key={f.id}
                  className={newIds?.has(f.id) ? 'is-new' : ''}
                  style={{ '--i': Math.min(i, 12) }}
                  onClick={(e) => onOpen(f, e.currentTarget.getBoundingClientRect())}
                >
                  <td>
                    <span className="job">{f.job_name}</span>
                    <span className="build">#{f.build_number}</span>
                  </td>
                  <td>
                    {f.category
                      ? <CategoryChip category={f.category} size="sm" />
                      : <span className="not-analysed">{f.status === 'failed' ? 'analysis failed' : 'analysing…'}</span>}
                  </td>
                  <td className="col-cause"><span className="cause">{f.status === 'failed' ? f.error_message || 'Analysis failed' : f.root_cause || 'Analysing…'}</span></td>
                  <td><ConfidenceMeter value={f.confidence} /></td>
                  <td className="col-model">
                    <span className={`model ${f.model_used?.includes('sonnet') ? 'is-escalated' : ''}`}>{modelName(f.model_used)}</span>
                  </td>
                  <td className="when"><time dateTime={f.timestamp}>{timeAgo(f.timestamp).replace(/^about /, '')}</time></td>
                  <td className="col-open">
                    <button
                      type="button"
                      className="row-open"
                      aria-label={`Open analysis for ${f.job_name} build ${f.build_number}`}
                      onClick={(e) => {
                        e.stopPropagation();
                        onOpen(f, e.currentTarget.closest('tr').getBoundingClientRect());
                      }}
                    >
                      <ArrowUpRight size={16} strokeWidth={1.75} aria-hidden="true" />
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {pages > 1 && (
        <nav className="pager" aria-label="Pages">
          <button type="button" className="icon-btn" onClick={() => onPage(page - 1)} disabled={page <= 1} aria-label="Previous page">
            <ChevronLeft size={16} strokeWidth={1.75} aria-hidden="true" />
          </button>
          <span>Page {page} of {pages}</span>
          <button type="button" className="icon-btn" onClick={() => onPage(page + 1)} disabled={page >= pages} aria-label="Next page">
            <ChevronRight size={16} strokeWidth={1.75} aria-hidden="true" />
          </button>
        </nav>
      )}
    </GlassCard>
  );
}

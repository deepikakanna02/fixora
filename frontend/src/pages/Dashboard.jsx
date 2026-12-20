import { lazy, Suspense, useMemo } from 'react';
import { RefreshCw } from 'lucide-react';
import StatsCards from '../components/StatsCards';
import FailureTable, { FilterBar } from '../components/FailureTable';
import RecurringCauses from '../components/RecurringCauses';
import ModelHealth from '../components/ModelHealth';
import { ChartCard } from '../components/ui';
import { CATEGORY_LABELS, rankCategories, timeAgo } from '../lib/categories';

// The 3D charts are their own chunk; a same-sized placeholder holds their space.
const CategoryBars3D = lazy(() => import('../components/charts/CategoryBars3D'));
const TrendSkyline3D = lazy(() => import('../components/charts/TrendSkyline3D'));
const chartSkeleton = (height) => <div className="chart-skeleton" style={{ height }} />;

function deriveStats({ trend, recent, cost, categories }) {
  const analysed30d = trend.reduce((s, d) => s + (d.count || 0), 0);
  const today = trend.length ? trend[trend.length - 1].count || 0 : 0;
  const scored = recent.filter((f) => f.status !== 'failed' && Number.isFinite(f.confidence));
  const avgConfidence = scored.length ? scored.reduce((s, f) => s + f.confidence, 0) / scored.length : 0;
  const needsReview = scored.filter((f) => f.confidence < 0.7).length;
  const paid = recent.filter((f) => f.model_used && f.model_used !== 'cache');
  const escalated = paid.length ? Math.round((paid.filter((f) => f.model_used.includes('sonnet')).length / paid.length) * 100) : 0;
  const month = cost?.this_month || { cost_usd: 0, analyzed_count: 0 };
  const ranked = rankCategories(categories);
  return {
    analysed30d,
    today,
    avgConfidence,
    needsReview,
    sampleSize: recent.length,
    monthCost: month.cost_usd || 0,
    perAnalysis: month.analyzed_count ? month.cost_usd / month.analyzed_count : 0,
    escalated,
    topCategory: ranked[0]?.category,
    topCount: ranked[0]?.count || 0,
  };
}

export default function Dashboard({ data, mode, refreshing, lastUpdated, onRefresh, filters, setFilters, onOpen, newIds, pageSize }) {
  const loading = mode === 'loading';
  const stats = useMemo(() => deriveStats(data), [data]);
  const ranked = useMemo(() => rankCategories(data.categories), [data.categories]);
  const { page, category, search, signature } = filters;
  const setCategory = (c) => setFilters((f) => ({ ...f, category: c || '', page: 1 }));
  const setSignature = (r) => {
    setFilters((f) => ({ ...f, signature: r ? { id: r.signature, text: r.signature_text } : null, page: 1 }));
    if (r) document.getElementById('history')?.scrollIntoView({ behavior: 'smooth', block: 'start' });
  };

  return (
    <main id="top" className="page">
      {/* index.html paints a static copy of this intro before the JS loads; keep the text in step. */}
      <section id="overview" className="intro" aria-labelledby="intro-title">
        <div>
          <h1 id="intro-title" className="intro-title">Pipeline health</h1>
          <p className="intro-sub">
            fixora reads failed CI logs, finds the lines that matter and asks Claude for the root cause, a fix and how sure it is.
          </p>
        </div>
        <div className="intro-meta">
          <span className="muted">{lastUpdated ? `Updated ${timeAgo(lastUpdated)}` : 'Connecting…'}</span>
          <button type="button" className={`btn btn-ghost ${refreshing ? 'is-spinning' : ''}`} onClick={onRefresh}>
            <RefreshCw size={15} strokeWidth={1.75} aria-hidden="true" /> Refresh
          </button>
        </div>
      </section>

      {/* While loading, the same layout renders with placeholders, so nothing moves when the data lands. */}
      <>
          {loading && <span className="sr-only" role="status">Loading the latest analyses</span>}
          <StatsCards stats={stats} loading={loading} />

          <FilterBar
            search={search}
            onSearch={(s) => setFilters((f) => ({ ...f, search: s, page: 1 }))}
            category={category}
            onCategory={setCategory}
            signature={signature}
            onClearSignature={() => setSignature(null)}
            total={data.list.total}
          />

          <div id="trends" className="charts">
            <ChartCard
              id="by-category"
              className="chart-card--bars"
              title="Failures by category"
              subtitle="Last 30 days · click a column to filter the history"
              table={(
                <table className="mini-table">
                  <thead><tr><th scope="col">Category</th><th scope="col">Failures</th></tr></thead>
                  <tbody>{ranked.map((r) => <tr key={r.category}><td>{CATEGORY_LABELS[r.category]}</td><td className="tnum">{r.count}</td></tr>)}</tbody>
                </table>
              )}
            >
              {loading ? chartSkeleton(300) : (
                <Suspense fallback={chartSkeleton(300)}>
                  <CategoryBars3D data={ranked} selected={category || null} onSelect={setCategory} />
                </Suspense>
              )}
            </ChartCard>

            <ChartCard
              id="daily"
              className="chart-card--trend"
              title="Daily failures"
              subtitle="Top four causes and the rest · hover a column for that day"
              table={(
                <table className="mini-table">
                  <thead><tr><th scope="col">Date</th><th scope="col">Failures</th><th scope="col">Breakdown</th></tr></thead>
                  <tbody>
                    {[...data.trend].reverse().map((d) => (
                      <tr key={d.date}>
                        <td className="tnum">{d.date}</td>
                        <td className="tnum">{d.count}</td>
                        <td>{Object.entries(d.categories || {}).map(([c, n]) => `${CATEGORY_LABELS[c] || c} ${n}`).join(', ') || '—'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            >
              {loading ? chartSkeleton(362) : (
                <Suspense fallback={chartSkeleton(362)}>
                  <TrendSkyline3D trend={data.trend} selected={category || null} onSelect={setCategory} />
                </Suspense>
              )}
            </ChartCard>
          </div>

          <RecurringCauses
            items={data.recurring || []}
            loading={loading}
            selected={signature?.id}
            onSelect={setSignature}
          />

          <ModelHealth stats={data.llm} loading={loading} />

          <section id="history" className="history-section" aria-labelledby="history-title">
            <h2 id="history-title" className="section-title">History</h2>
            <FailureTable
              items={data.list.items}
              total={data.list.total}
              page={page}
              pageSize={pageSize}
              onPage={(p) => setFilters((f) => ({ ...f, page: p }))}
              onOpen={onOpen}
              newIds={newIds}
              refreshing={refreshing}
              replayKey={`${page}-${category}-${search}-${signature?.id || ''}`}
              loading={loading}
              skeletonRows={pageSize}
            />
          </section>
      </>

      <footer className="footer">
        <span>fixora · FastAPI, Claude, React</span>
        <span>{mode === 'demo' ? 'Showing generated demo data' : ''}</span>
      </footer>
    </main>
  );
}

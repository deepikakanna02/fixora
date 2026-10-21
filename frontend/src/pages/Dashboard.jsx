import React, { useState, useEffect, useCallback } from 'react';
import StatsCards from '../components/StatsCards';
import CategoryChart from '../components/CategoryChart';
import FailureTable from '../components/FailureTable';
import FailureDetailModal from '../components/FailureDetailModal';
import LoadingSpinner from '../components/LoadingSpinner';
import TrendChart from '../components/TrendChart';
import { getFailures, getCategoryStats, getCostStats } from '../api/client';

// ---------------------------------------------------------------------------
// Mock data – shown when the FastAPI backend is not reachable
// ---------------------------------------------------------------------------
const MOCK_FAILURES = [
  { id: 1, job_name: 'backend-api/main', build_number: 142, timestamp: new Date(Date.now() - 3600000).toISOString(), category: 'BUILD_ERROR', confidence: 0.95, model_used: 'claude-3-haiku-20240307', estimated_cost_usd: 0.00054, root_cause: 'Maven compilation failed: UserRepository class not found at Service.java:87', suggested_fix: 'Add missing import for UserRepository and verify pom.xml dependency.', status: 'completed' },
  { id: 2, job_name: 'frontend-build/develop', build_number: 890, timestamp: new Date(Date.now() - 7200000).toISOString(), category: 'DEPENDENCY_ERROR', confidence: 0.92, model_used: 'claude-3-haiku-20240307', estimated_cost_usd: 0.00045, root_cause: 'npm ERESOLVE: unable to resolve dependency tree for react-router-dom peer conflict', suggested_fix: 'Pin react-router-dom to v6.x or run npm install --legacy-peer-deps', status: 'completed' },
  { id: 3, job_name: 'data-pipeline/daily-sync', build_number: 45, timestamp: new Date(Date.now() - 14400000).toISOString(), category: 'TEST_FAILURE', confidence: 0.88, model_used: 'claude-3-haiku-20240307', estimated_cost_usd: 0.00028, root_cause: 'AssertionError: Expected 500 rows but got 498 in test_data_extraction', suggested_fix: 'Verify source database for missing rows or update test assertion threshold.', status: 'completed' },
  { id: 4, job_name: 'mobile-app/ios-release', build_number: 210, timestamp: new Date(Date.now() - 86400000).toISOString(), category: 'NETWORK_TIMEOUT', confidence: 0.96, model_used: 'claude-3-haiku-20240307', estimated_cost_usd: 0.00020, root_cause: 'CocoaPods timed out fetching specs from GitHub on port 443', suggested_fix: 'Retry the build or add GitHub IP ranges to your CI firewall allowlist.', status: 'completed' },
  { id: 5, job_name: 'k8s-deploy/prod', build_number: 77, timestamp: new Date(Date.now() - 172800000).toISOString(), category: 'DEPLOY_ERROR', confidence: 0.90, model_used: 'claude-3-haiku-20240307', estimated_cost_usd: 0.00065, root_cause: 'Helm upgrade failed: timed out waiting for Deployment readiness condition', suggested_fix: 'kubectl logs -l app=api-service to inspect crash loops. Check liveness probe config.', status: 'completed' },
  { id: 6, job_name: 'ml-training-pipeline', build_number: 12, timestamp: new Date(Date.now() - 259200000).toISOString(), category: 'OOM_KILL', confidence: 0.97, model_used: 'claude-3-5-sonnet-20241022', estimated_cost_usd: 0.00350, root_cause: 'Python training process killed (exit 137) — exceeded container memory limit during matrix op', suggested_fix: 'Increase container memory limit to 16Gi or reduce batch size in training config.', status: 'completed' },
  { id: 7, job_name: 'auth-service/docker-build', build_number: 333, timestamp: new Date(Date.now() - 345600000).toISOString(), category: 'DOCKER_ERROR', confidence: 0.98, model_used: 'claude-3-haiku-20240307', estimated_cost_usd: 0.00015, root_cause: 'Docker COPY failed: config/prod.yaml not found in build context', suggested_fix: 'Ensure config/prod.yaml is committed and not excluded by .dockerignore', status: 'completed' },
  { id: 8, job_name: 'infra-terraform', build_number: 56, timestamp: new Date(Date.now() - 432000000).toISOString(), category: 'CONFIG_ERROR', confidence: 0.94, model_used: 'claude-3-haiku-20240307', estimated_cost_usd: 0.00038, root_cause: 'Terraform invalid syntax: region = us-east-1 must be a quoted string', suggested_fix: 'Change to region = "us-east-1" in main.tf line 14.', status: 'completed' },
];

const MOCK_STATS = [
  { category: 'BUILD_ERROR', count: 24 },
  { category: 'TEST_FAILURE', count: 18 },
  { category: 'DEPENDENCY_ERROR', count: 11 },
  { category: 'NETWORK_TIMEOUT', count: 8 },
  { category: 'DEPLOY_ERROR', count: 7 },
  { category: 'OOM_KILL', count: 5 },
  { category: 'DOCKER_ERROR', count: 4 },
  { category: 'CONFIG_ERROR', count: 3 },
];

const CATEGORIES = ['BUILD_ERROR','TEST_FAILURE','DEPENDENCY_ERROR','NETWORK_TIMEOUT','OOM_KILL','DOCKER_ERROR','CONFIG_ERROR','LINT_ERROR','DEPLOY_ERROR','UNKNOWN'];

// ---------------------------------------------------------------------------
// Dashboard
// ---------------------------------------------------------------------------

const Dashboard = () => {
  const [failures, setFailures] = useState([]);
  const [stats, setStats] = useState([]);
  const [costStats, setCostStats] = useState(null);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [usingMock, setUsingMock] = useState(false);
  const [selectedFailure, setSelectedFailure] = useState(null);

  // Filters
  const [search, setSearch] = useState('');
  const [categoryFilter, setCategoryFilter] = useState('');
  const [page, setPage] = useState(1);
  const PAGE_SIZE = 10;

  const fetchData = useCallback(async () => {
    try {
      setLoading(true);
      setError(null);

      const params = { page, page_size: PAGE_SIZE };
      if (categoryFilter) params.category = categoryFilter;
      if (search) params.job_name = search;

      const [failuresRes, statsRes, costRes] = await Promise.all([
        getFailures(params),
        getCategoryStats(),
        getCostStats(),
      ]);

      setFailures(failuresRes.data.items ?? failuresRes.data);
      setTotal(failuresRes.data.total ?? failuresRes.data.length);
      setStats(statsRes.data);
      setCostStats(costRes.data);
      setUsingMock(false);
    } catch {
      // Fall back to demo data when backend is not running
      setFailures(MOCK_FAILURES);
      setStats(MOCK_STATS);
      setCostStats({ this_month: { cost_usd: 0.0432 } });
      setTotal(MOCK_FAILURES.length);
      setUsingMock(true);
    } finally {
      setLoading(false);
    }
  }, [page, categoryFilter, search]);

  useEffect(() => {
    fetchData();
    const interval = setInterval(fetchData, 30000);
    return () => clearInterval(interval);
  }, [fetchData]);

  // Derived stats
  const mostCommon = stats.length > 0
    ? stats.reduce((a, b) => (a.count > b.count ? a : b))
    : null;
  const avgConf = failures.length > 0
    ? failures.reduce((acc, f) => acc + (f.confidence ?? 0), 0) / failures.length
    : 0;
  const recent24h = failures.filter(f => {
    const ts = new Date(f.timestamp).getTime();
    return Date.now() - ts < 86_400_000;
  }).length;

  return (
    <div className="animate-fade-in" style={{ display: 'flex', flexDirection: 'column', gap: '2rem' }}>

      {/* Header row */}
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '1rem' }}>
        <div>
          <h2 style={{ fontSize: '1.875rem', marginBottom: '0.25rem' }}>Pipeline Overview</h2>
          <p style={{ color: 'var(--text-secondary)', margin: 0 }}>
            Real-time AI analysis of CI/CD failures
            {usingMock && (
              <span style={{ marginLeft: '0.75rem', fontSize: '0.75rem', padding: '2px 8px', background: 'rgba(251,191,36,0.15)', border: '1px solid rgba(251,191,36,0.4)', borderRadius: '20px', color: '#fbbf24' }}>
                Demo mode — backend offline
              </span>
            )}
          </p>
        </div>
        <button className="btn btn-primary" onClick={fetchData}>
          <svg width="16" height="16" fill="none" stroke="currentColor" viewBox="0 0 24 24" style={{ marginRight: '0.5rem' }}>
            <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M4 4v5h.582m15.356 2A8.001 8.001 0 004.582 9m0 0H9m11 11v-5h-.581m0 0a8.003 8.003 0 01-15.357-2m15.357 2H15" />
          </svg>
          Refresh
        </button>
      </div>

      {/* Error banner */}
      {error && (
        <div className="glass-panel" style={{ padding: '1rem', background: 'rgba(239,68,68,0.1)', border: '1px solid var(--color-build-error)', color: 'var(--color-build-error)' }}>
          {error}
        </div>
      )}

      {loading && failures.length === 0 ? (
        <LoadingSpinner />
      ) : (
        <>
          {/* Stats cards */}
          <StatsCards
            total={total}
            mostCommon={mostCommon}
            avgConfidence={avgConf}
            recentCount={recent24h}
            monthlyCost={costStats?.this_month?.cost_usd ?? 0}
          />

          {/* Chart + Activity row */}
          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1.4fr', gap: '1.5rem' }}>
            <CategoryChart data={stats} />

            <div className="glass-panel" style={{ padding: '1.5rem', display: 'flex', flexDirection: 'column' }}>
              <h3 style={{ marginBottom: '1.5rem', color: 'var(--text-secondary)', fontSize: '0.75rem', textTransform: 'uppercase', letterSpacing: '0.1em', margin: '0 0 1rem 0' }}>
                Recent Activity
              </h3>
              <div style={{ display: 'flex', flexDirection: 'column', gap: '0.75rem' }}>
                {failures.slice(0, 5).map(f => (
                  <div
                    key={f.id}
                    style={{ display: 'flex', alignItems: 'center', gap: '1rem', padding: '0.75rem', background: 'rgba(255,255,255,0.02)', borderRadius: '8px', cursor: 'pointer' }}
                    onClick={() => setSelectedFailure(f)}
                  >
                    <div style={{ width: '8px', height: '8px', borderRadius: '50%', flexShrink: 0, background: f.category === 'BUILD_ERROR' ? 'var(--color-build-error)' : f.category === 'TEST_FAILURE' ? 'var(--color-test-failure)' : 'var(--accent-primary)' }} />
                    <div style={{ flex: 1, minWidth: 0 }}>
                      <div className="mono" style={{ fontSize: '0.8rem', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{f.job_name} #{f.build_number}</div>
                      <div style={{ fontSize: '0.7rem', color: 'var(--text-secondary)' }}>{f.category} · {f.model_used}</div>
                    </div>
                    <span style={{ fontSize: '0.7rem', color: 'var(--text-secondary)', flexShrink: 0 }}>
                      {Math.round((Date.now() - new Date(f.timestamp).getTime()) / 60000)}m ago
                    </span>
                  </div>
                ))}
              </div>
            </div>
          </div>

          <TrendChart days={30} />

          {/* Table section */}
          <div>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '1rem', flexWrap: 'wrap', gap: '1rem' }}>
              <h3 style={{ color: 'var(--text-primary)', fontSize: '1.1rem', margin: 0 }}>
                Failure History
                <span style={{ marginLeft: '0.75rem', fontSize: '0.8rem', color: 'var(--text-secondary)', fontWeight: 400 }}>({total} total)</span>
              </h3>
              <div style={{ display: 'flex', gap: '0.75rem', flexWrap: 'wrap' }}>
                <input
                  type="text"
                  placeholder="Search job name…"
                  className="input-control"
                  value={search}
                  onChange={e => { setSearch(e.target.value); setPage(1); }}
                />
                <select
                  className="input-control"
                  value={categoryFilter}
                  onChange={e => { setCategoryFilter(e.target.value); setPage(1); }}
                >
                  <option value="">All Categories</option>
                  {CATEGORIES.map(c => <option key={c} value={c}>{c.replace(/_/g, ' ')}</option>)}
                </select>
              </div>
            </div>

            <FailureTable failures={failures} onRowClick={setSelectedFailure} />

            {/* Pagination */}
            {total > PAGE_SIZE && (
              <div style={{ display: 'flex', justifyContent: 'center', gap: '0.5rem', marginTop: '1.5rem' }}>
                <button className="btn" disabled={page === 1} onClick={() => setPage(p => p - 1)}>← Prev</button>
                <span style={{ padding: '0.5rem 1rem', color: 'var(--text-secondary)' }}>
                  Page {page} of {Math.ceil(total / PAGE_SIZE)}
                </span>
                <button className="btn" disabled={page >= Math.ceil(total / PAGE_SIZE)} onClick={() => setPage(p => p + 1)}>Next →</button>
              </div>
            )}
          </div>
        </>
      )}

      {selectedFailure && (
        <FailureDetailModal failure={selectedFailure} onClose={() => setSelectedFailure(null)} />
      )}
    </div>
  );
};

export default Dashboard;

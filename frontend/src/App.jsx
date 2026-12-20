/**
 * App shell: the map background, top bar, dashboard, dialogs and toasts.
 * Owns the data (live API or demo), the WebSocket feed, and Lenis smooth
 * scrolling.
 */
import { lazy, Suspense, useCallback, useEffect, useRef, useState } from 'react';
import 'lenis/dist/lenis.css';
import Navbar from './components/Navbar';
import Dashboard from './pages/Dashboard';
import LiveToast, { useToasts } from './components/LiveToast';
import { useWebSocket } from './hooks/useWebSocket';
import { useDashboardData } from './hooks/useDashboardData';
import { getFailure } from './api/client';
import { categoryColor } from './lib/categories';
import { pulseMap } from './lib/regions';
import { prefersReducedMotion } from './lib/motion';

// Loaded after first paint: the map starts on idle and the dialogs on demand.
const MapBackground = lazy(() => import('./components/MapBackground'));
const FailureDetailModal = lazy(() => import('./components/FailureDetailModal'));
const AnalyzeDialog = lazy(() => import('./components/AnalyzeDialog'));
const GitHubDialog = lazy(() => import('./components/GitHubDialog'));

const PAGE_SIZE = 10;

export default function App() {
  const [filters, setFilters] = useState({ page: 1, category: '', search: '', signature: null });
  const [events, setEvents] = useState([]);
  const [unread, setUnread] = useState(0);
  const [newIds, setNewIds] = useState(() => new Set());
  const [detail, setDetail] = useState(null); // { failure, originRect }
  const [analyzing, setAnalyzing] = useState(false);
  const [importing, setImporting] = useState(false);
  const [demoRepos, setDemoRepos] = useState([]);
  const { toasts, addToast, dismiss } = useToasts();
  const reloadRef = useRef(null);

  const handleEvent = useCallback((message, failure) => {
    if (message.type !== 'analysis_complete') return;
    const ev = { ...message, _failure: failure };
    setEvents((prev) => [ev, ...prev].slice(0, 10));
    setUnread((n) => n + 1);
    addToast(ev);
    pulseMap(message.job_name, categoryColor(message.category));
    const id = message.record_id;
    setNewIds((prev) => new Set(prev).add(id));
    setTimeout(() => setNewIds((prev) => {
      const next = new Set(prev);
      next.delete(id);
      return next;
    }), 4000);
  }, [addToast]);

  const { mode, data, refreshing, lastUpdated, reload, retryLive, addDemoFailure, getDetail, demoImport } = useDashboardData({
    page: filters.page,
    pageSize: PAGE_SIZE,
    category: filters.category,
    search: filters.search,
    signature: filters.signature?.id,
    onEvent: handleEvent,
  });
  reloadRef.current = reload;

  const onSocket = useCallback((msg) => {
    handleEvent(msg);
    reloadRef.current?.();
  }, [handleEvent]);
  const { connected } = useWebSocket(onSocket, mode === 'live');

  // Smooth scrolling (and smooth in-page anchor links), unless motion is reduced.
  useEffect(() => {
    if (prefersReducedMotion()) return undefined;
    let lenis;
    let cancelled = false;
    import('lenis').then(({ default: Lenis }) => {
      if (!cancelled) lenis = new Lenis({ autoRaf: true, anchors: { offset: -96 }, lerp: 0.12 });
    });
    return () => {
      cancelled = true;
      lenis?.destroy();
    };
  }, []);

  const openFailure = useCallback((failure, originRect) => setDetail({ failure, originRect }), []);

  const openEvent = useCallback(async (ev) => {
    if (ev._failure) {
      setDetail({ failure: ev._failure });
      return;
    }
    try {
      const { data: rec } = await getFailure(ev.record_id);
      setDetail({ failure: rec });
    } catch {
      setDetail({ failure: { ...ev, id: ev.record_id, status: 'completed' } });
    }
  }, []);

  return (
    <>
      <Suspense fallback={null}>
        <MapBackground />
      </Suspense>
      <a className="skip-link" href="#overview">Skip to content</a>
      <Navbar
        mode={mode}
        connected={connected}
        events={events}
        unread={unread}
        onSeen={() => setUnread(0)}
        onAnalyze={() => setAnalyzing(true)}
        onGithub={() => setImporting(true)}
        onRetryLive={retryLive}
        onOpenEvent={openEvent}
      />
      <Dashboard
        data={data}
        mode={mode}
        refreshing={refreshing}
        lastUpdated={lastUpdated}
        onRefresh={() => reload()}
        filters={filters}
        setFilters={setFilters}
        onOpen={openFailure}
        newIds={newIds}
        pageSize={PAGE_SIZE}
      />
      <LiveToast toasts={toasts} dismiss={dismiss} onOpen={(t) => { dismiss(t.id); openEvent(t); }} />
      <Suspense fallback={null}>
        {detail && (
          <FailureDetailModal
            failure={detail.failure}
            originRect={detail.originRect}
            onClose={() => setDetail(null)}
            getDetail={getDetail}
            onShowRecurring={(id, text) => {
              setDetail(null);
              setFilters((f) => ({ ...f, signature: { id, text }, page: 1 }));
              setTimeout(() => document.getElementById('history')?.scrollIntoView({ behavior: 'smooth', block: 'start' }), 50);
            }}
          />
        )}
      {analyzing && (
        <AnalyzeDialog
          mode={mode}
          onClose={() => setAnalyzing(false)}
          onDemoResult={(record) => {
            const failure = addDemoFailure(record);
            if (failure) {
              pulseMap(failure.job_name, categoryColor(failure.category));
              setNewIds((prev) => new Set(prev).add(failure.id));
            }
          }}
          onOpenRecord={() => reload()}
        />
      )}
      {importing && (
        <GitHubDialog
          mode={mode}
          onClose={() => setImporting(false)}
          demoRepos={demoRepos}
          setDemoRepos={setDemoRepos}
          onImported={() => reload()}
          onDemoImport={(fullName) => {
            const records = demoImport(fullName);
            records.forEach((r, i) => setTimeout(() => {
              const failure = addDemoFailure(r);
              if (failure) {
                pulseMap(failure.job_name, categoryColor(failure.category));
                setNewIds((prev) => new Set(prev).add(failure.id));
              }
            }, i * 350));
            return records.length;
          }}
        />
      )}
      </Suspense>
    </>
  );
}

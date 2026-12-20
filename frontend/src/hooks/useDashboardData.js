/**
 * Loads everything the dashboard shows. Tries the API first; if it cannot be
 * reached, switches to seeded demo data for the session and simulates a new
 * failure every few seconds so the live parts of the UI can be seen working.
 */
import { useCallback, useEffect, useRef, useState } from 'react';
import { api } from '../api/client';

// The demo data generator is only downloaded when the API cannot be reached.
const loadDemo = () => import('../lib/demoData');

const EMPTY = { list: { items: [], total: 0 }, recent: [], categories: [], cost: null, trend: [] };
const SAMPLE = 100; // recent analyses used for confidence and escalation figures

// Static deploys (no API) set VITE_DEMO=true; ?demo in the URL does the same.
const DEMO_ONLY = import.meta.env.VITE_DEMO === 'true'
  || (typeof window !== 'undefined' && new URLSearchParams(window.location.search).has('demo'));

export function useDashboardData({ page, pageSize, category, search, onEvent }) {
  const [mode, setMode] = useState('loading'); // 'loading' | 'live' | 'demo'
  const [data, setData] = useState(EMPTY);
  const [refreshing, setRefreshing] = useState(false);
  const [lastUpdated, setLastUpdated] = useState(null);
  const demo = useRef(null);
  const liveOk = useRef(false);
  const query = useRef({ page, pageSize, category, search });
  query.current = { page, pageSize, category, search };
  const onEventRef = useRef(onEvent);
  onEventRef.current = onEvent;

  const fromDemo = useCallback(() => {
    const { failures, lib } = demo.current;
    const { queryFailures, categoryStats, costStats, trendStats } = lib;
    const q = query.current;
    setData({
      list: queryFailures(failures, { page: q.page, page_size: q.pageSize, category: q.category, job_name: q.search }),
      recent: failures.slice(0, SAMPLE),
      categories: categoryStats(failures),
      cost: costStats(failures),
      trend: trendStats(failures, 30),
    });
    setLastUpdated(new Date());
  }, []);

  const startDemo = useCallback(async () => {
    if (!demo.current) {
      const lib = await loadDemo();
      const failures = lib.createDemoFailures(7);
      demo.current = { lib, failures, rand: lib.seededRandom(42), nextId: failures.length + 1 };
    }
    setMode('demo');
    fromDemo();
  }, [fromDemo]);

  const load = useCallback(async ({ forceLive = false } = {}) => {
    if (demo.current && !forceLive) {
      fromDemo();
      return;
    }
    if (DEMO_ONLY && !forceLive) {
      await startDemo();
      return;
    }
    setRefreshing(true);
    const q = query.current;
    try {
      // One cheap probe before the five data calls, so an offline API costs a
      // single failed request instead of five.
      if (!liveOk.current) {
        await api.get('/health', { timeout: 2500 });
        liveOk.current = true;
      }
      const params = { page: q.page, page_size: q.pageSize };
      if (q.category) params.category = q.category;
      if (q.search) params.job_name = q.search;
      const opts = { timeout: 4000 };
      const [list, recent, categories, cost, trend] = await Promise.all([
        api.get('/failures', { params, ...opts }),
        api.get('/failures', { params: { page: 1, page_size: SAMPLE }, ...opts }),
        api.get('/failures/stats/categories', opts),
        api.get('/failures/stats/cost', opts),
        api.get('/failures/stats/trends', { params: { days: 30 }, ...opts }),
      ]);
      demo.current = null;
      setMode('live');
      setData({ list: list.data, recent: recent.data.items ?? [], categories: categories.data, cost: cost.data, trend: trend.data });
      setLastUpdated(new Date());
    } catch {
      liveOk.current = false;
      await startDemo();
    } finally {
      setRefreshing(false);
    }
  }, [fromDemo, startDemo]);

  // Reload when filters or the page change.
  useEffect(() => {
    load();
  }, [load, page, pageSize, category, search]);

  // Live mode: poll every 30 s as a fallback to the WebSocket.
  useEffect(() => {
    if (mode !== 'live') return undefined;
    const t = setInterval(() => load(), 30_000);
    return () => clearInterval(t);
  }, [mode, load]);

  // Demo mode: a new simulated failure every 9-15 s while the tab is visible.
  useEffect(() => {
    if (mode !== 'demo') return undefined;
    let timer;
    const next = () => {
      timer = setTimeout(() => {
        const d = demo.current;
        if (d && !document.hidden) {
          const { failure, message } = d.lib.makeDemoEvent(d.rand, d.nextId++);
          d.failures = [failure, ...d.failures].slice(0, 400);
          fromDemo();
          onEventRef.current?.(message, failure);
        }
        next();
      }, 9000 + Math.random() * 6000);
    };
    next();
    return () => clearTimeout(timer);
  }, [mode, fromDemo]);

  /** Adds an analysis made in the demo "Analyse a log" dialog to the history. */
  const addDemoFailure = useCallback((record) => {
    const d = demo.current;
    if (!d) return null;
    const failure = { ...record, id: d.nextId++ };
    d.failures = [failure, ...d.failures];
    fromDemo();
    return failure;
  }, [fromDemo]);

  return { mode, data, refreshing, lastUpdated, reload: load, retryLive: () => load({ forceLive: true }), addDemoFailure };
}

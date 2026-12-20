/**
 * Small fetch wrapper for the fixora API, shaped like the axios calls it
 * replaced: resolves to { data }, rejects with err.response = { status, data }
 * on HTTP errors, and aborts after `timeout` ms.
 */
const API_BASE = (import.meta.env.VITE_API_URL || 'http://localhost:8000').replace(/\/$/, '');

async function request(method, path, { params, body, timeout = 15000 } = {}) {
  const url = new URL(API_BASE + path);
  for (const [k, v] of Object.entries(params || {})) {
    if (v !== undefined && v !== null && v !== '') url.searchParams.set(k, v);
  }
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeout);
  try {
    const res = await fetch(url, {
      method,
      signal: controller.signal,
      headers: body ? { 'Content-Type': 'application/json' } : undefined,
      body: body ? JSON.stringify(body) : undefined,
    });
    const text = await res.text();
    let data = null;
    try {
      data = text ? JSON.parse(text) : null;
    } catch {
      data = text;
    }
    if (!res.ok) {
      const err = new Error(`Request failed with status ${res.status}`);
      err.response = { status: res.status, data };
      throw err;
    }
    return { data, status: res.status };
  } catch (err) {
    if (err.name === 'AbortError') throw new Error(`The API did not answer within ${timeout / 1000} s.`);
    throw err;
  } finally {
    clearTimeout(timer);
  }
}

export const api = {
  get: (path, opts) => request('GET', path, opts),
  post: (path, body, opts) => request('POST', path, { ...opts, body }),
};

export const getFailures = (params) => api.get('/failures', { params });
export const getFailure = (id) => api.get(`/failures/${id}`);
export const getCategoryStats = () => api.get('/failures/stats/categories');
export const getCostStats = () => api.get('/failures/stats/cost');
export const getHealth = () => api.get('/health', { timeout: 2500 });
export const analyzeFailure = (body) => api.post('/analyze-failure', body);

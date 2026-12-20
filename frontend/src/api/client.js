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
    // FormData sets its own multipart boundary header; everything else is JSON.
    const isForm = typeof FormData !== 'undefined' && body instanceof FormData;
    const res = await fetch(url, {
      method,
      signal: controller.signal,
      headers: body && !isForm ? { 'Content-Type': 'application/json' } : undefined,
      body: body ? (isForm ? body : JSON.stringify(body)) : undefined,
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
  delete: (path, opts) => request('DELETE', path, opts),
};

/**
 * The API's error message for a failed request, or a fallback. Errors come as
 * {detail, code, request_id}; validation errors add `message`, which names the
 * field ("job_name: String should have at least 1 character").
 */
export function errorMessage(err, fallback = 'Something went wrong.') {
  const data = err?.response?.data;
  if (typeof data?.message === 'string') return data.message;
  const detail = data?.detail;
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail) && detail[0]?.msg) return detail[0].msg;
  return err?.message || fallback;
}

export const getFailures = (params) => api.get('/failures', { params });
export const getFailure = (id) => api.get(`/failures/${id}`);
export const getCategoryStats = () => api.get('/failures/stats/categories');
export const getCostStats = () => api.get('/failures/stats/cost');
export const getHealth = () => api.get('/health', { timeout: 2500 });
export const analyzeFailure = (body) => api.post('/analyze-failure', body);
export const getRecurring = (params) => api.get('/failures/stats/recurring', { params });

export function uploadLog(file, jobName, buildNumber = 0) {
  const form = new FormData();
  form.append('file', file);
  form.append('job_name', jobName);
  form.append('build_number', String(buildNumber));
  return api.post('/analyze-failure/upload', form, { timeout: 30000 });
}

export const getGithubStatus = () => api.get('/github/status');
export const listRepos = () => api.get('/github/repos');
export const connectRepo = (fullName) => api.post('/github/repos', { full_name: fullName });
export const disconnectRepo = (id) => api.delete(`/github/repos/${id}`);
export const syncRepo = (id, maxRuns = 10) => api.post(`/github/repos/${id}/sync?max_runs=${maxRuns}`, undefined, { timeout: 60000 });

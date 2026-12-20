import { useEffect, useRef, useState } from 'react';
import { ArrowUpRight, GitBranch, LoaderCircle, RefreshCw, Sparkles, X } from 'lucide-react';
import Dialog from './Dialog';
import {
  connectRepo, disconnectRepo, errorMessage, getGithubStatus, listRepos, syncRepo,
} from '../api/client';
import { timeAgo } from '../lib/categories';

const REPO = /^[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+$/;
const API_BASE = (import.meta.env.VITE_API_URL || 'http://localhost:8000').replace(/\/$/, '');

/** "owner/repo" from what people paste: a URL, a .git remote or the bare name. */
export function parseRepo(input) {
  const s = String(input || '').trim()
    .replace(/^https?:\/\/(www\.)?github\.com\//i, '')
    .replace(/^git@github\.com:/i, '')
    .replace(/\.git$/i, '')
    .replace(/\/+$/, '');
  const [owner, repo] = s.split('/');
  const name = owner && repo ? `${owner}/${repo}` : s;
  return REPO.test(name) ? name : null;
}

function syncSummary(r) {
  if (!r) return '';
  const jobs = (n) => `${n} failed ${n === 1 ? 'job' : 'jobs'}`;
  if (!r.runs_checked) return `${r.repo}: no failed runs found.`;
  if (!r.imported) return `${r.repo}: nothing new, ${jobs(r.skipped)} already in the history.`;
  return `${r.repo}: imported ${jobs(r.imported)} from ${r.runs_checked} failed ${r.runs_checked === 1 ? 'run' : 'runs'}; analysing now.`;
}

/**
 * Connect GitHub repositories and pull their failed Actions runs into the
 * history. Demo mode simulates it with generated jobs.
 */
export default function GitHubDialog({ mode, onClose, demoRepos, setDemoRepos, onDemoImport, onImported }) {
  const live = mode === 'live';
  const [input, setInput] = useState('');
  const [error, setError] = useState('');
  const [repos, setRepos] = useState(live ? null : demoRepos);
  const [status, setStatus] = useState(null);
  const [busy, setBusy] = useState({}); // repo id -> 'sync' | 'remove'
  const [connecting, setConnecting] = useState(false);
  const [armed, setArmed] = useState(null); // repo id awaiting a second click to disconnect
  const [message, setMessage] = useState('');
  const mounted = useRef(true);
  useEffect(() => () => { mounted.current = false; }, []);

  useEffect(() => {
    if (!live) return;
    listRepos().then(({ data }) => mounted.current && setRepos(data)).catch((e) => setError(errorMessage(e)));
    getGithubStatus().then(({ data }) => mounted.current && setStatus(data)).catch(() => {});
  }, [live]);

  useEffect(() => { if (!live) setRepos(demoRepos); }, [live, demoRepos]);

  useEffect(() => {
    if (armed == null) return undefined;
    const t = setTimeout(() => setArmed(null), 3000);
    return () => clearTimeout(t);
  }, [armed]);

  const sync = async (repo) => {
    setBusy((b) => ({ ...b, [repo.id]: 'sync' }));
    setMessage('');
    try {
      if (live) {
        const { data } = await syncRepo(repo.id);
        setMessage(syncSummary(data));
        if (data.imported) onImported?.();
        const { data: fresh } = await listRepos();
        if (mounted.current) setRepos(fresh);
      } else {
        await new Promise((r) => setTimeout(r, 900));
        const imported = onDemoImport(repo.full_name);
        setDemoRepos((list) => list.map((r) => (r.id === repo.id
          ? { ...r, last_synced_at: new Date().toISOString(), imported_count: r.imported_count + imported, last_sync_error: null }
          : r)));
        setMessage(syncSummary({ repo: repo.full_name, runs_checked: imported, imported, skipped: 0 }));
      }
    } catch (e) {
      setMessage('');
      setError(errorMessage(e));
      if (live) listRepos().then(({ data }) => mounted.current && setRepos(data)).catch(() => {});
    } finally {
      if (mounted.current) setBusy((b) => ({ ...b, [repo.id]: undefined }));
    }
  };

  const connect = async (e) => {
    e.preventDefault();
    const name = parseRepo(input);
    if (!name) {
      setError('Enter a repository as owner/repo, or paste its GitHub URL.');
      return;
    }
    setError('');
    setConnecting(true);
    try {
      let repo;
      if (live) {
        ({ data: repo } = await connectRepo(name));
        setRepos((list) => (list?.some((r) => r.id === repo.id) ? list : [...(list || []), repo]));
      } else {
        repo = demoRepos.find((r) => r.full_name.toLowerCase() === name.toLowerCase());
        if (!repo) {
          repo = { id: Date.now(), full_name: name, html_url: null, private: false, added_at: new Date().toISOString(), last_synced_at: null, last_sync_error: null, imported_count: 0 };
          setDemoRepos((list) => [...list, repo]);
        }
      }
      setInput('');
      await sync(repo);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      if (mounted.current) setConnecting(false);
    }
  };

  const remove = async (repo) => {
    if (armed !== repo.id) {
      setArmed(repo.id);
      return;
    }
    setArmed(null);
    setBusy((b) => ({ ...b, [repo.id]: 'remove' }));
    try {
      if (live) await disconnectRepo(repo.id);
      const drop = (list) => list.filter((r) => r.id !== repo.id);
      if (live) setRepos(drop);
      else setDemoRepos(drop);
      setMessage(`Disconnected ${repo.full_name}. Its imported failures stay in the history.`);
    } catch (e) {
      setError(errorMessage(e));
      setBusy((b) => ({ ...b, [repo.id]: undefined }));
    }
  };

  return (
    <Dialog
      title="Import from GitHub Actions"
      subtitle={live
        ? <span className="muted">Pulls the failed jobs of the newest failed workflow runs and analyses their logs.</span>
        : <span className="demo-note"><Sparkles size={14} strokeWidth={1.75} aria-hidden="true" /> Demo mode: simulated, nothing is sent to GitHub.</span>}
      onClose={onClose}
    >
      {live && status && !status.token_configured && (
        <div className="callout callout--warn">
          <h3>The server has no GitHub token</h3>
          <p>Repositories can be connected, but GitHub only serves job logs to authenticated callers. Set <code>GITHUB_TOKEN</code> on the API (a fine-grained token with read access to Actions) and sync again.</p>
        </div>
      )}

      <form className="gh-form" onSubmit={connect} noValidate>
        <label className="field-label" htmlFor="gh-repo">Repository</label>
        <div className="gh-row">
          <input
            id="gh-repo"
            className="input"
            placeholder="owner/repo or https://github.com/owner/repo"
            value={input}
            onChange={(e) => { setInput(e.target.value); if (error) setError(''); }}
            aria-invalid={Boolean(error)}
            aria-describedby={error ? 'gh-error' : undefined}
            autoComplete="off"
            spellCheck={false}
            data-autofocus
          />
          <button type="submit" className="btn btn-primary" disabled={connecting}>
            {connecting ? <LoaderCircle size={16} className="spin" aria-hidden="true" /> : <GitBranch size={16} strokeWidth={1.75} aria-hidden="true" />}
            Connect
          </button>
        </div>
        {error && <p id="gh-error" className="field-error" role="alert">{error}</p>}
      </form>

      <p className="gh-message" aria-live="polite">{message}</p>

      {repos === null ? (
        <div className="gh-list" aria-hidden="true"><span className="skeleton skeleton--line" /></div>
      ) : repos.length === 0 ? (
        <p className="empty-note">No repositories connected yet.</p>
      ) : (
        <ul className="gh-list">
          {repos.map((r) => (
            <li key={r.id} className="gh-repo">
              <div className="gh-repo-main">
                <span className="mono gh-repo-name">
                  {r.html_url
                    ? <a href={r.html_url} target="_blank" rel="noreferrer">{r.full_name} <ArrowUpRight size={13} strokeWidth={2} aria-hidden="true" /></a>
                    : r.full_name}
                </span>
                <span className={`gh-repo-meta ${r.last_sync_error ? 'is-error' : ''}`}>
                  {r.last_sync_error
                    ? r.last_sync_error
                    : r.last_synced_at
                      ? `Synced ${timeAgo(r.last_synced_at)} · ${r.imported_count} imported`
                      : 'Not synced yet'}
                </span>
              </div>
              <button type="button" className="chip-btn" onClick={() => sync(r)} disabled={Boolean(busy[r.id])}>
                <RefreshCw size={13} strokeWidth={2} className={busy[r.id] === 'sync' ? 'spin' : ''} aria-hidden="true" />
                {busy[r.id] === 'sync' ? 'Syncing' : 'Sync now'}
              </button>
              <button
                type="button"
                className={`chip-btn chip-btn--danger ${armed === r.id ? 'is-armed' : ''}`}
                onClick={() => remove(r)}
                disabled={Boolean(busy[r.id])}
                aria-label={armed === r.id ? `Confirm disconnecting ${r.full_name}` : `Disconnect ${r.full_name}`}
              >
                <X size={13} strokeWidth={2} aria-hidden="true" />
                {armed === r.id ? 'Confirm' : 'Disconnect'}
              </button>
            </li>
          ))}
        </ul>
      )}

      <details className="gh-webhook">
        <summary>Import failures automatically</summary>
        <p>
          In the repository&apos;s <em>Settings → Webhooks</em>, add <code>{API_BASE}/webhooks/github</code> with content
          type <code>application/json</code>, the secret from <code>GITHUB_WEBHOOK_SECRET</code>, and the
          {' '}<em>Workflow runs</em> event. Every failed run is then imported and analysed as it happens.
          {live && status && !status.webhook_configured && ' The server has no webhook secret set yet, so it will refuse webhooks until it does.'}
        </p>
      </details>
    </Dialog>
  );
}

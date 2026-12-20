import { useEffect, useMemo, useState } from 'react';
import { ArrowUpRight, Check, Copy, Repeat } from 'lucide-react';
import Dialog from './Dialog';
import { CategoryChip, ConfidenceMeter } from './ui';
import { modelName } from './FailureTable';
import { timeAgo } from '../lib/categories';

const KEYWORD = /error|err!|fail|exception|killed|denied|timed? ?out|not found|cannot|invalid|exit code/i;
const CONTEXT = 2; // lines shown around each evidence line
const MAX_FULL_LINES = 400;

export const SOURCE_LABELS = {
  github: 'GitHub Actions',
  jenkins: 'Jenkins',
  upload: 'Uploaded file',
  paste: 'Pasted log',
  api: 'API',
};

export function CopyButton({ text, label = 'Copy fix' }) {
  const [copied, setCopied] = useState(false);
  return (
    <button
      type="button"
      className={`chip-btn copy-btn ${copied ? 'is-done' : ''}`}
      onClick={async () => {
        try {
          await navigator.clipboard.writeText(text);
          setCopied(true);
          setTimeout(() => setCopied(false), 1600);
        } catch {
          setCopied(false);
        }
      }}
    >
      <span className="copy-icons" aria-hidden="true">
        <Copy size={14} strokeWidth={1.75} />
        <Check size={14} strokeWidth={2} />
      </span>
      <span aria-live="polite">{copied ? 'Copied' : label}</span>
    </button>
  );
}

/** Log lines with the ones the diagnosis rests on highlighted; `gap` rows mark skipped lines. */
export function LogLines({ lines, label = 'Log lines' }) {
  return (
    <pre className="log" tabIndex={0} aria-label={label}>
      {lines.map((l, i) => (l.gap ? (
        <span key={`gap-${i}`} className="log-line log-gap"><span className="log-no" aria-hidden="true">⋯</span><span className="sr-only">{l.gap} lines skipped</span>{'\n'}</span>
      ) : (
        <span key={l.line} className={`log-line ${l.hit ? 'is-hit' : ''}`}>
          <span className="log-no" aria-hidden="true">{l.line}</span>
          {l.text}
          {l.hit && <span className="sr-only"> (evidence)</span>}
          {'\n'}
        </span>
      )))}
    </pre>
  );
}

/**
 * The evidence lines with CONTEXT lines around each, from the stored log.
 * Without the log, the evidence lines alone; without evidence, keyword hits.
 */
export function evidenceView(snippet, evidence, full = false) {
  const lines = snippet ? snippet.split('\n') : [];
  const cited = new Set((evidence || []).map((e) => e.line));
  if (!lines.length) return (evidence || []).map((e) => ({ line: e.line, text: e.text, hit: true }));
  const hit = (n) => (cited.size ? cited.has(n) : KEYWORD.test(lines[n - 1]));
  if (full) return lines.slice(0, MAX_FULL_LINES).map((text, i) => ({ line: i + 1, text, hit: hit(i + 1) }));

  const keep = new Set();
  lines.forEach((_, i) => {
    if (!hit(i + 1)) return;
    for (let k = Math.max(1, i + 1 - CONTEXT); k <= Math.min(lines.length, i + 1 + CONTEXT); k++) keep.add(k);
  });
  if (!keep.size) return lines.slice(-12).map((text, i) => ({ line: lines.length - 11 + i, text, hit: false })).filter((l) => l.line > 0);
  const out = [];
  let prev = 0;
  for (const n of [...keep].sort((a, b) => a - b)) {
    if (n > prev + 1) out.push({ gap: n - prev - 1 });
    out.push({ line: n, text: lines[n - 1], hit: hit(n) });
    prev = n;
  }
  if (prev < lines.length) out.push({ gap: lines.length - prev });
  return out;
}

export default function FailureDetailModal({ failure: summary, originRect, onClose, getDetail, onShowRecurring }) {
  const [failure, setFailure] = useState(summary);
  const [loadingDetail, setLoadingDetail] = useState(!('evidence' in summary && 'recurrence' in summary));
  const [full, setFull] = useState(false);

  useEffect(() => {
    if (!loadingDetail || !getDetail || summary.id == null) {
      setLoadingDetail(false);
      return undefined;
    }
    let live = true;
    getDetail(summary.id)
      .then((rec) => { if (live && rec) setFailure((f) => ({ ...f, ...rec })); })
      .catch(() => {})
      .finally(() => { if (live) setLoadingDetail(false); });
    return () => { live = false; };
    // Load once per opened record.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [summary.id]);

  const lines = useMemo(
    () => evidenceView(failure.cleaned_log_snippet, failure.evidence, full),
    [failure.cleaned_log_snippet, failure.evidence, full],
  );
  const escalated = failure.model_used?.includes('sonnet');
  const cited = failure.evidence?.length || 0;
  const rec = failure.recurrence;

  return (
    <Dialog
      title={<><span className="mono">{failure.job_name}</span> <span className="muted">#{failure.build_number}</span></>}
      subtitle={(
        <>
          {failure.category && <CategoryChip category={failure.category} />}
          <span className="muted">{new Date(failure.timestamp).toLocaleString()}</span>
          {failure.source && <span className="source-tag">{SOURCE_LABELS[failure.source] || failure.source}</span>}
          {failure.source_url && (
            <a className="text-link" href={failure.source_url} target="_blank" rel="noreferrer">
              Open run <ArrowUpRight size={13} strokeWidth={2} aria-hidden="true" />
            </a>
          )}
        </>
      )}
      originRect={originRect}
      onClose={onClose}
      wide
    >
      {failure.status === 'failed' ? (
        <div className="callout callout--danger">
          <h3>The analysis did not finish</h3>
          <p>{failure.error_message || 'No error message was recorded.'}</p>
        </div>
      ) : (
        <div className="detail-grid">
          <section className="callout">
            <h3>Root cause</h3>
            <p>{failure.root_cause || 'Still analysing…'}</p>
          </section>
          <section className="callout callout--fix">
            <div className="callout-head">
              <h3>Suggested fix</h3>
              {failure.suggested_fix && <CopyButton text={failure.suggested_fix} />}
            </div>
            <p>{failure.suggested_fix || '—'}</p>
          </section>
        </div>
      )}

      {rec && rec.count > 1 && (
        <div className="recur-note">
          <Repeat size={16} strokeWidth={1.75} aria-hidden="true" />
          <p>
            <strong>Seen {rec.count} times</strong>, first {timeAgo(rec.first_seen)}
            {rec.jobs.length > 1 ? ` in ${rec.jobs.length} jobs` : ''}.
          </p>
          {onShowRecurring && failure.signature && (
            <button type="button" className="chip-btn" onClick={() => onShowRecurring(failure.signature, failure.signature_text)}>
              Show all
            </button>
          )}
        </div>
      )}

      <dl className="facts">
        <div><dt>Confidence</dt><dd><ConfidenceMeter value={failure.confidence} /></dd></div>
        <div><dt>Model</dt><dd>{modelName(failure.model_used)}{escalated && <span className="muted"> · escalated</span>}</dd></div>
        <div><dt>Tokens</dt><dd className="tnum">{((failure.prompt_tokens || 0) + (failure.completion_tokens || 0)).toLocaleString()}</dd></div>
        <div><dt>Cost</dt><dd className="tnum">${(failure.estimated_cost_usd ?? 0).toFixed(5)}</dd></div>
        {failure.is_duplicate && <div><dt>Reused</dt><dd>Same log as #{failure.duplicate_of_id ?? 'an earlier run'}</dd></div>}
      </dl>

      <section className="evidence" aria-busy={loadingDetail}>
        <div className="evidence-head">
          <h3>
            {!cited ? 'Log lines'
              : failure.status === 'failed' ? 'Error lines found in the log'
                : `The ${cited === 1 ? 'line' : `${cited} lines`} the diagnosis used`}
          </h3>
          {failure.cleaned_log_snippet && (
            <button type="button" className="chip-btn" onClick={() => setFull((v) => !v)} aria-pressed={full}>
              {full ? 'Evidence only' : 'Full log'}
            </button>
          )}
        </div>
        {loadingDetail ? (
          <div className="log log--loading" aria-hidden="true">
            {[72, 54, 88, 40].map((w, i) => <span key={i} className="skeleton skeleton--line" style={{ width: `${w}%` }} />)}
          </div>
        ) : lines.length ? (
          <LogLines lines={lines} label={cited ? 'Evidence lines with context' : 'Log lines'} />
        ) : (
          <p className="muted">No log was stored for this failure.</p>
        )}
      </section>

      {failure.llm_calls?.length > 0 && <ModelCalls calls={failure.llm_calls} />}
    </Dialog>
  );
}

const TIER_LABELS = { fast: 'first pass', strong: 'escalated', fallback: 'fallback' };
const STATUS_LABELS = {
  ok: 'ok', timeout: 'timed out', overloaded: 'overloaded', rate_limited: 'rate limited',
  connection_error: 'connection error', error: 'error', refused: 'declined',
  truncated: 'cut off', invalid: 'invalid answer',
};

/** Every request made for this analysis, retries included, as the API logged them. */
export function ModelCalls({ calls }) {
  const failed = calls.filter((c) => c.status !== 'ok').length;
  const ms = calls.reduce((t, c) => t + c.latency_ms, 0);
  return (
    <details className="calls">
      <summary>
        Model calls <span className="muted">· {calls.length} {calls.length === 1 ? 'request' : 'requests'}
          {failed ? `, ${failed} failed` : ''} · {(ms / 1000).toFixed(1)} s</span>
      </summary>
      <div className="table-scroll">
        <table className="mini-table calls-table">
          <thead>
            <tr>
              <th scope="col">Model</th>
              <th scope="col">Outcome</th>
              <th scope="col" className="num">Latency</th>
              <th scope="col" className="num">Tokens in (cached) / out</th>
              <th scope="col" className="num">Cost</th>
            </tr>
          </thead>
          <tbody>
            {calls.map((c) => (
              <tr key={c.id ?? `${c.model}-${c.tier}-${c.attempt}`}>
                <td>
                  {modelName(c.model)} <span className="muted">· {TIER_LABELS[c.tier] || c.tier}
                    {c.attempt > 1 ? `, try ${c.attempt}` : ''}</span>
                </td>
                <td>
                  <span className={`call-status ${c.status === 'ok' ? 'is-ok' : 'is-bad'}`} title={c.error || undefined}>
                    {STATUS_LABELS[c.status] || c.status}
                  </span>
                </td>
                <td className="num tnum">{c.latency_ms < 1000 ? `${Math.round(c.latency_ms)} ms` : `${(c.latency_ms / 1000).toFixed(1)} s`}</td>
                <td className="num tnum">
                  {(c.input_tokens + c.cache_read_tokens + c.cache_write_tokens).toLocaleString()}
                  {c.cache_read_tokens ? ` (${c.cache_read_tokens.toLocaleString()})` : ''} / {c.output_tokens.toLocaleString()}
                </td>
                <td className="num tnum">${c.cost_usd.toFixed(5)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </details>
  );
}

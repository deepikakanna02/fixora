import { useState } from 'react';
import { Check, Copy } from 'lucide-react';
import Dialog from './Dialog';
import { CategoryChip, ConfidenceMeter } from './ui';
import { modelName } from './FailureTable';

const EVIDENCE = /error|err!|fail|exception|killed|denied|timed? ?out|not found|cannot|invalid|exit code/i;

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

/** Log lines with the ones that explain the failure highlighted. */
export function LogLines({ lines }) {
  return (
    <pre className="log" tabIndex={0} aria-label="Log lines">
      {lines.map((l) => (
        <span key={l.line} className={`log-line ${l.hit ? 'is-hit' : ''}`}>
          <span className="log-no" aria-hidden="true">{l.line}</span>
          {l.text}
          {l.hit && <span className="sr-only"> (evidence)</span>}
          {'\n'}
        </span>
      ))}
    </pre>
  );
}

export default function FailureDetailModal({ failure, originRect, onClose }) {
  const snippet = failure.cleaned_log_snippet
    ? failure.cleaned_log_snippet.split('\n').slice(0, 40).map((text, i) => ({ line: i + 1, text, hit: EVIDENCE.test(text) }))
    : null;
  const escalated = failure.model_used?.includes('sonnet');

  return (
    <Dialog
      title={<><span className="mono">{failure.job_name}</span> <span className="muted">#{failure.build_number}</span></>}
      subtitle={<><CategoryChip category={failure.category} /> <span className="muted">{new Date(failure.timestamp).toLocaleString()}</span></>}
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

      <dl className="facts">
        <div><dt>Confidence</dt><dd><ConfidenceMeter value={failure.confidence} /></dd></div>
        <div><dt>Model</dt><dd>{modelName(failure.model_used)}{escalated && <span className="muted"> · escalated</span>}</dd></div>
        <div><dt>Tokens</dt><dd className="tnum">{((failure.prompt_tokens || 0) + (failure.completion_tokens || 0)).toLocaleString()}</dd></div>
        <div><dt>Cost</dt><dd className="tnum">${(failure.estimated_cost_usd ?? 0).toFixed(5)}</dd></div>
        {failure.is_duplicate && <div><dt>Reused</dt><dd>Same log as #{failure.duplicate_of_id ?? 'an earlier run'}</dd></div>}
      </dl>

      {snippet && (
        <section className="evidence">
          <h3>Log lines the model saw</h3>
          <LogLines lines={snippet} />
        </section>
      )}
    </Dialog>
  );
}

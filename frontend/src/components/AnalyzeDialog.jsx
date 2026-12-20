import { useEffect, useRef, useState } from 'react';
import { Check, LoaderCircle, Sparkles } from 'lucide-react';
import Dialog from './Dialog';
import { CategoryChip, ConfidenceMeter } from './ui';
import { CopyButton, LogLines } from './FailureDetailModal';
import { modelName } from './FailureTable';
import { analyzeFailure, getFailure } from '../api/client';
import { diagnoseDemoLog, SAMPLE_LOGS } from '../lib/demoData';
import { prefersReducedMotion } from '../lib/motion';

const wait = (ms) => new Promise((r) => setTimeout(r, prefersReducedMotion() ? 0 : ms));
const NOISE = /^\s*$|^\[Pipeline\]|^\[\d{4}-\d\d-\d\d|^#\d+ (DONE|CACHED)|WARN deprecated/;
const HIT = /error|err!|fail|exception|killed|denied|timed? ?out|not found|cannot|invalid|exit code/i;

function Stage({ state, children, detail }) {
  return (
    <li className={`stage is-${state}`}>
      <span className="stage-icon" aria-hidden="true">
        {state === 'done' ? <Check size={14} strokeWidth={2.25} /> : state === 'active' ? <LoaderCircle size={14} strokeWidth={2} /> : null}
      </span>
      <span>
        {children}
        {detail && <span className="stage-detail">{detail}</span>}
      </span>
    </li>
  );
}

/**
 * Paste a failed CI log and get a diagnosis. In live mode this calls
 * POST /analyze-failure and polls the record; in demo mode it plays the same
 * pipeline stages with keyword rules standing in for Claude.
 */
export default function AnalyzeDialog({ mode, onClose, onDemoResult, onOpenRecord }) {
  const [job, setJob] = useState('web/checkout');
  const [log, setLog] = useState('');
  const [error, setError] = useState('');
  const [phase, setPhase] = useState('form'); // form | running | done | failed
  const [stages, setStages] = useState([]);
  const [result, setResult] = useState(null);
  const cancelled = useRef(false);
  useEffect(() => () => { cancelled.current = true; }, []);

  const setStage = (i, patch) => setStages((s) => s.map((x, k) => (k === i ? { ...x, ...patch } : x)));

  const runDemo = async () => {
    const t0 = performance.now();
    const lines = log.split(/\r?\n/);
    const kept = lines.filter((l) => !NOISE.test(l));
    const d = diagnoseDemoLog(log);
    const escalate = d.confidence < 0.7;
    setStages([
      { label: 'Cleaning the log', state: 'active' },
      { label: 'Finding the evidence', state: 'idle' },
      { label: 'Asking Claude Haiku 5.5', state: 'idle' },
      ...(escalate ? [{ label: 'Low confidence, escalating to Sonnet 5.5', state: 'idle' }] : []),
    ]);
    await wait(650);
    setStage(0, { state: 'done', detail: `${lines.length} lines → ${kept.length} after removing timestamps and pipeline noise` });
    setStage(1, { state: 'active' });
    await wait(700);
    setStage(1, { state: 'done', detail: `${d.evidence.length} ${d.evidence.length === 1 ? 'line explains' : 'lines explain'} the failure` });
    setStage(2, { state: 'active' });
    await wait(900);
    setStage(2, { state: 'done', detail: `confidence ${Math.round(d.confidence * 100)}%` });
    if (escalate) {
      setStage(3, { state: 'active' });
      await wait(900);
      setStage(3, { state: 'done' });
    }
    if (cancelled.current) return;
    const model = escalate ? 'claude-sonnet-5-5' : 'claude-haiku-5-5';
    const record = {
      job_name: job.trim() || 'my-service/main',
      build_number: 1000 + Math.floor(Math.random() * 9000),
      timestamp: new Date().toISOString(),
      category: d.category,
      root_cause: d.root_cause,
      suggested_fix: d.suggested_fix,
      confidence: d.confidence,
      model_used: model,
      prompt_tokens: 1800,
      completion_tokens: 220,
      estimated_cost_usd: escalate ? 0.00653 : 0.00029,
      status: 'completed',
      is_duplicate: false,
      cleaned_log_snippet: kept.join('\n'),
    };
    setResult({ record, evidence: lines.map((text, i) => ({ line: i + 1, text, hit: HIT.test(text) })), ms: performance.now() - t0 });
    setPhase('done');
  };

  const runLive = async () => {
    const t0 = performance.now();
    setStages([
      { label: 'Sending the log to the API', state: 'active' },
      { label: 'Analysing (cleaning, evidence, Claude)', state: 'idle' },
    ]);
    const { data } = await analyzeFailure({ job_name: job.trim() || 'my-service/main', build_number: Math.floor(Date.now() / 1000) % 100000, log_content: log });
    setStage(0, { state: 'done', detail: `queued as record #${data.id}` });
    setStage(1, { state: 'active' });
    for (let i = 0; i < 60 && !cancelled.current; i++) {
      await wait(1500);
      const { data: rec } = await getFailure(data.id);
      if (rec.status === 'completed' || rec.status === 'failed') {
        if (rec.status === 'failed') throw new Error(rec.error_message || 'The analysis failed.');
        setStage(1, { state: 'done' });
        const evidence = (rec.cleaned_log_snippet || log).split('\n').map((text, k) => ({ line: k + 1, text, hit: HIT.test(text) }));
        setResult({ record: rec, evidence, ms: performance.now() - t0 });
        setPhase('done');
        return;
      }
    }
    throw new Error('The analysis is taking longer than 90 seconds. It will appear in the history when it finishes.');
  };

  const submit = async (e) => {
    e.preventDefault();
    if (log.trim().length < 20) {
      setError('Paste at least a few lines of the failed log, or load a sample.');
      return;
    }
    setError('');
    setPhase('running');
    try {
      await (mode === 'live' ? runLive() : runDemo());
    } catch (err) {
      if (cancelled.current) return;
      setError(err?.response?.data?.detail?.toString?.() || err.message || 'Something went wrong.');
      setPhase('failed');
    }
  };

  const reset = () => {
    setPhase('form');
    setStages([]);
    setResult(null);
    setError('');
  };

  return (
    <Dialog
      title="Analyse a failed CI log"
      subtitle={mode === 'live'
        ? <span className="muted">Sent to the fixora API and analysed by Claude.</span>
        : <span className="demo-note"><Sparkles size={14} strokeWidth={1.75} aria-hidden="true" /> Demo mode: simulated with keyword rules, nothing leaves your browser.</span>}
      onClose={onClose}
      wide
    >
      {phase === 'form' && (
        <form className="analyze-form" onSubmit={submit} noValidate>
          <label className="field-label" htmlFor="az-job">Job name</label>
          <input id="az-job" className="input" value={job} onChange={(e) => setJob(e.target.value)} autoComplete="off" />
          <div className="field-row">
            <label className="field-label" htmlFor="az-log">Log output</label>
            <div className="samples" role="group" aria-label="Load a sample log">
              {Object.keys(SAMPLE_LOGS).map((name) => (
                <button key={name} type="button" className="chip-btn" onClick={() => { setLog(SAMPLE_LOGS[name]); setError(''); }}>
                  {name}
                </button>
              ))}
            </div>
          </div>
          <textarea
            id="az-log"
            className="input input--log"
            rows={11}
            spellCheck={false}
            placeholder="Paste the end of a failed build log here"
            value={log}
            onChange={(e) => { setLog(e.target.value); if (error) setError(''); }}
            aria-invalid={Boolean(error)}
            aria-describedby={error ? 'az-error' : undefined}
            data-autofocus
          />
          {error && <p id="az-error" className="field-error" role="alert">{error}</p>}
          <div className="dialog-actions">
            <button type="button" className="btn btn-ghost" onClick={onClose}>Cancel</button>
            <button type="submit" className="btn btn-primary"><Sparkles size={16} strokeWidth={1.75} aria-hidden="true" /> Analyse</button>
          </div>
        </form>
      )}

      {phase !== 'form' && (
        <ol className="stages" aria-live="polite">
          {stages.map((s, i) => <Stage key={i} state={s.state} detail={s.detail}>{s.label}</Stage>)}
        </ol>
      )}

      {phase === 'failed' && (
        <>
          <div className="callout callout--danger" role="alert"><h3>Could not analyse this log</h3><p>{error}</p></div>
          <div className="dialog-actions"><button type="button" className="btn btn-ghost" onClick={reset}>Try again</button></div>
        </>
      )}

      {phase === 'done' && result && (
        <div className="result">
          <div className="result-head">
            <CategoryChip category={result.record.category} />
            <ConfidenceMeter value={result.record.confidence} />
            <span className="muted">{modelName(result.record.model_used)} · {(result.ms / 1000).toFixed(1)} s · ${Number(result.record.estimated_cost_usd || 0).toFixed(5)}</span>
          </div>
          <div className="detail-grid">
            <section className="callout"><h3>Root cause</h3><p>{result.record.root_cause}</p></section>
            <section className="callout callout--fix">
              <div className="callout-head"><h3>Suggested fix</h3><CopyButton text={result.record.suggested_fix} /></div>
              <p>{result.record.suggested_fix}</p>
            </section>
          </div>
          <section className="evidence">
            <h3>Evidence from the log</h3>
            <LogLines lines={result.evidence.slice(-30)} />
          </section>
          <div className="dialog-actions">
            <button type="button" className="btn btn-ghost" onClick={reset}>Analyse another</button>
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => {
                if (mode === 'live') onOpenRecord?.(result.record);
                else onDemoResult?.(result.record);
                onClose();
              }}
            >
              Add to history
            </button>
          </div>
        </div>
      )}
    </Dialog>
  );
}

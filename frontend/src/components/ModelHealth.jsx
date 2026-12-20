import { Cpu } from 'lucide-react';
import { GlassCard } from './ui';
import { modelName } from './FailureTable';

export const formatMs = (ms) => {
  if (ms == null) return '—';
  return ms < 1000 ? `${Math.round(ms)} ms` : `${(ms / 1000).toFixed(ms < 10000 ? 1 : 0)} s`;
};
export const formatUsd = (v) => {
  if (v == null) return '—';
  if (v === 0) return '$0';
  return `$${v < 0.01 ? v.toFixed(5) : v.toFixed(3)}`;
};
const formatPct = (v) => (v == null ? '—' : `${(v * 100).toFixed(v > 0 && v < 0.1 ? 1 : 0)}%`);

/**
 * How the model side is doing, from the llm_calls log: latency per analysis,
 * cost, failed calls and caching. Single headline numbers, so tiles rather
 * than charts, with a per-model breakdown underneath.
 */
export default function ModelHealth({ stats, loading }) {
  const empty = !loading && (!stats || stats.calls === 0);
  const s = stats || {};
  const metrics = stats && !empty ? [
    {
      key: 'latency',
      label: 'Time per analysis',
      value: formatMs(s.analysis_latency_ms.p50),
      foot: `median · p95 ${formatMs(s.analysis_latency_ms.p95)}`,
    },
    {
      key: 'cost',
      label: 'Cost per analysis',
      value: formatUsd(s.cost_per_analysis),
      foot: `${formatUsd(s.cost_usd)} for ${s.analyses} ${s.analyses === 1 ? 'analysis' : 'analyses'}`,
    },
    {
      key: 'errors',
      label: 'Calls that failed',
      value: formatPct(s.error_rate),
      foot: `${s.retries} retried · ${s.fallbacks} fell back to Sonnet`,
    },
    {
      key: 'cache',
      label: 'Prompt read from cache',
      value: formatPct(s.prompt_cache_hit_ratio),
      foot: s.dedup_hit_rate == null
        ? 'No completed analyses to reuse yet'
        : `${formatPct(s.dedup_hit_rate)} of logs answered from an earlier analysis`,
    },
  ] : [];

  return (
    <GlassCard tilt={false} className="model-card" aria-labelledby="model-title">
      <div className="card-head">
        <div>
          <h2 id="model-title" className="card-title">Model performance</h2>
          <p className="card-sub">Last {s.days || 7} days · every Claude call is logged with its latency, tokens and cost</p>
        </div>
        <Cpu size={18} strokeWidth={1.75} className="card-icon" aria-hidden="true" />
      </div>

      {loading ? (
        <div className="model-metrics" aria-hidden="true">
          {[0, 1, 2, 3].map((i) => (
            <div key={i} className="model-metric">
              <span className="skeleton skeleton--line" /><span className="skeleton skeleton--value" />
            </div>
          ))}
        </div>
      ) : empty ? (
        <p className="empty-note">No model calls in the last {s.days || 7} days.</p>
      ) : (
        <>
          <dl className="model-metrics">
            {metrics.map((m, i) => (
              <div key={m.key} className="model-metric" style={{ '--i': i }}>
                <dt>{m.label}</dt>
                <dd className="model-value tnum">{m.value}</dd>
                <dd className="model-foot">{m.foot}</dd>
              </div>
            ))}
          </dl>
          <div className="table-scroll">
            <table className="mini-table model-table">
              <caption className="sr-only">Calls by model</caption>
              <thead>
                <tr>
                  <th scope="col">Model</th>
                  <th scope="col" className="num">Calls</th>
                  <th scope="col" className="num">Failed</th>
                  <th scope="col" className="num">Median latency</th>
                  <th scope="col" className="num">Tokens in / out</th>
                  <th scope="col" className="num">Cost</th>
                </tr>
              </thead>
              <tbody>
                {s.by_model.map((m) => (
                  <tr key={m.model}>
                    <td>{modelName(m.model)}</td>
                    <td className="num tnum">{m.calls}</td>
                    <td className="num tnum">{m.errors}</td>
                    <td className="num tnum">{formatMs(m.latency_ms.p50)}</td>
                    <td className="num tnum">{(m.input_tokens + m.cache_read_tokens).toLocaleString()} / {m.output_tokens.toLocaleString()}</td>
                    <td className="num tnum">{formatUsd(m.cost_usd)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </GlassCard>
  );
}

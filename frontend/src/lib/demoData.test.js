import { describe, expect, it } from 'vitest';
import {
  categoryStats, costStats, createDemoFailures, diagnoseDemoLog, makeDemoEvent, queryFailures, SAMPLE_LOGS, seededRandom, trendStats,
} from './demoData';
import { CATEGORIES } from './categories';

const NOW = Date.UTC(2026, 11, 20, 12, 0, 0);

describe('seededRandom', () => {
  it('repeats for the same seed and stays in [0, 1)', () => {
    const a = seededRandom(3);
    const b = seededRandom(3);
    for (let i = 0; i < 50; i++) {
      const v = a();
      expect(v).toBe(b());
      expect(v).toBeGreaterThanOrEqual(0);
      expect(v).toBeLessThan(1);
    }
  });
});

describe('createDemoFailures', () => {
  const failures = createDemoFailures(7, NOW);

  it('is deterministic', () => {
    expect(createDemoFailures(7, NOW)).toEqual(failures);
  });

  it('creates about a month of failures, newest first', () => {
    expect(failures.length).toBeGreaterThan(100);
    expect(failures.length).toBeLessThan(250);
    for (let i = 1; i < failures.length; i++) {
      expect(new Date(failures[i - 1].timestamp) >= new Date(failures[i].timestamp)).toBe(true);
    }
  });

  it('uses the API record shape and known categories', () => {
    for (const f of failures) {
      expect(CATEGORIES).toContain(f.category);
      expect(f.confidence).toBeGreaterThan(0);
      expect(f.confidence).toBeLessThanOrEqual(1);
      expect(typeof f.root_cause).toBe('string');
      expect(typeof f.suggested_fix).toBe('string');
      expect(f.status).toBe('completed');
    }
  });

  it('includes cached duplicates and Sonnet escalations', () => {
    expect(failures.some((f) => f.model_used === 'cache' && f.estimated_cost_usd === 0)).toBe(true);
    expect(failures.some((f) => f.model_used.includes('sonnet'))).toBe(true);
    expect(failures.some((f) => f.confidence < 0.7)).toBe(true);
  });
});

describe('API-shaped helpers', () => {
  const failures = createDemoFailures(7, NOW);

  it('paginates and filters like GET /failures', () => {
    const page = queryFailures(failures, { page: 2, page_size: 10 });
    expect(page.items).toHaveLength(10);
    expect(page.total).toBe(failures.length);
    expect(page.items[0]).toBe(failures[10]);
    const cat = failures[0].category;
    const filtered = queryFailures(failures, { category: cat.toLowerCase(), page_size: 100 });
    expect(filtered.items.every((f) => f.category === cat)).toBe(true);
    expect(queryFailures(failures, { job_name: 'PAYMENTS' }).items.every((f) => f.job_name.includes('payments'))).toBe(true);
  });

  it('counts categories that add up to the total', () => {
    const stats = categoryStats(failures);
    expect(stats.reduce((s, r) => s + r.count, 0)).toBe(failures.length);
    expect(stats[0].count).toBeGreaterThanOrEqual(stats[stats.length - 1].count);
  });

  it('buckets 30 days of trends', () => {
    const trend = trendStats(failures, 30, NOW);
    expect(trend).toHaveLength(30);
    expect(trend[29].date).toBe('2026-12-20');
    for (const d of trend) {
      expect(Object.values(d.categories).reduce((s, n) => s + n, 0)).toBe(d.count);
    }
  });

  it('adds up costs', () => {
    const cost = costStats(failures, NOW);
    expect(cost.all_time.analyzed_count).toBe(failures.length);
    expect(cost.this_month.cost_usd).toBeLessThanOrEqual(cost.all_time.cost_usd);
    expect(cost.all_time.total_tokens).toBe(cost.all_time.prompt_tokens + cost.all_time.completion_tokens);
  });

  it('builds a WebSocket-shaped event', () => {
    const { failure, message } = makeDemoEvent(seededRandom(1), 999, NOW);
    expect(message.type).toBe('analysis_complete');
    expect(message.record_id).toBe(999);
    expect(message.job_name).toBe(failure.job_name);
    expect(message.category).toBe(failure.category);
  });
});

describe('diagnoseDemoLog', () => {
  it.each([
    ['npm peer conflict', 'DEPENDENCY_ERROR'],
    ['Out of memory', 'OOM_KILL'],
    ['Docker COPY failed', 'DOCKER_ERROR'],
  ])('classifies the "%s" sample as %s', (name, category) => {
    const d = diagnoseDemoLog(SAMPLE_LOGS[name]);
    expect(d.category).toBe(category);
    expect(d.confidence).toBeGreaterThanOrEqual(0.7);
    expect(d.evidence.length).toBeGreaterThan(0);
    expect(d.evidence.length).toBeLessThanOrEqual(6);
  });

  it('points evidence at real line numbers', () => {
    const log = SAMPLE_LOGS['Out of memory'];
    const lines = log.split('\n');
    for (const e of diagnoseDemoLog(log).evidence) expect(lines[e.line - 1].trim()).toBe(e.text);
  });

  it('is unsure about logs it does not recognise', () => {
    const d = diagnoseDemoLog('step one\nstep two\nall good here');
    expect(d.category).toBe('UNKNOWN');
    expect(d.confidence).toBeLessThan(0.7);
  });
});

/**
 * Demo data: used when the API is not reachable (for example on the static
 * deploy). Seeded, so every visit shows the same history, and shaped exactly
 * like the API responses so the components cannot tell the difference.
 * Every screen that shows it is labelled "Demo data".
 */
import { CATEGORIES } from './categories';

/** Small deterministic PRNG (mulberry32). */
export function seededRandom(seed) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

const pick = (rand, items) => items[Math.floor(rand() * items.length)];

function weighted(rand, entries) {
  const total = entries.reduce((s, [, w]) => s + w, 0);
  let r = rand() * total;
  for (const [value, w] of entries) {
    r -= w;
    if (r <= 0) return value;
  }
  return entries[entries.length - 1][0];
}

export const DEMO_JOBS = [
  'web/checkout', 'api/payments', 'api/auth', 'ml/train-nightly', 'infra/terraform',
  'mobile/ios-release', 'data/daily-sync', 'web/marketing-site', 'api/search', 'k8s/deploy-prod',
];

const CATEGORY_WEIGHTS = [
  ['DEPENDENCY_ERROR', 22], ['TEST_FAILURE', 20], ['BUILD_ERROR', 16], ['NETWORK_TIMEOUT', 10],
  ['DOCKER_ERROR', 8], ['DEPLOY_ERROR', 8], ['OOM_KILL', 6], ['CONFIG_ERROR', 6], ['LINT_ERROR', 3], ['UNKNOWN', 1],
];

/**
 * Scenarios per category: root cause, fix, the cleaned log the pipeline
 * would store, the lines the model cited, and the normalised primary error
 * line (the signature text, as app/evidence.py would produce it).
 */
const SCENARIOS = {
  DEPENDENCY_ERROR: [
    {
      cause: 'npm ERESOLVE: react-router-dom@5.3.4 needs react@^17, the lockfile has react@18.3.1.',
      fix: 'Upgrade react-router-dom to 6.x, or pin react to 17 until the router is migrated.',
      log: '+ npm ci\nnpm WARN deprecated inflight@1.0.6\nnpm ERR! code ERESOLVE\nnpm ERR! ERESOLVE could not resolve\nnpm ERR! While resolving: web-checkout@2.4.0\nnpm ERR! Found: react@18.3.1\nnpm ERR! peer react@"^17.0.0" from react-router-dom@5.3.4\nERROR: script returned exit code 1',
      ev: [3, 6, 7],
      sig: 'npm err! code eresolve',
    },
    {
      cause: 'pip could not resolve numpy: pandas 2.2 needs numpy>=1.26, requirements pin numpy==1.24.',
      fix: 'Relax the numpy pin to >=1.26,<2 and regenerate the lock file.',
      log: 'Collecting pandas==2.2.0\nCollecting numpy==1.24.4\nERROR: Cannot install -r requirements.txt (line 4) and pandas==2.2.0 because these package versions have conflicting dependencies.\nThe conflict is caused by:\n    pandas 2.2.0 depends on numpy>=1.26.0\nERROR: ResolutionImpossible',
      ev: [3, 5, 6],
      sig: 'error: cannot install -r requirements.txt (line <n>) and pandas==<n>.<n>.<n> because these package versions have conflicting dependencies.',
    },
  ],
  TEST_FAILURE: [
    {
      cause: 'test_payment_retry timed out after 30 s waiting for the mocked gateway; the retry backoff now exceeds the test timeout.',
      fix: 'Patch the backoff in the test, or raise the timeout for this test only.',
      log: '============ test session starts ============\ncollected 214 items\ntests/test_payments.py ........F...\n___________ test_payment_retry ___________\n    await client.charge(order)\nE   TimeoutError: gateway did not answer within 30.0 s\nFAILED tests/test_payments.py::test_payment_retry - TimeoutError\n==== 1 failed, 213 passed in 48.2s ====',
      ev: [6, 7],
      sig: 'timeouterror: gateway did not answer within <n>.<n> s',
    },
    {
      cause: 'AssertionError in test_invoice_totals: expected 1180.00, got 1179.99 after the rounding change.',
      fix: 'Round with Decimal and ROUND_HALF_UP in calculate_total, as before the refactor.',
      log: 'tests/test_invoice.py ..F.\n_________ test_invoice_totals _________\n>       assert total == Decimal("1180.00")\nE       AssertionError: assert Decimal(\'1179.99\') == Decimal(\'1180.00\')\nFAILED tests/test_invoice.py::test_invoice_totals - AssertionError\n==== 1 failed, 63 passed in 3.1s ====',
      ev: [3, 4, 5],
      sig: "assertionerror: assert decimal('<n>.<n>') == decimal('<n>.<n>')",
    },
  ],
  BUILD_ERROR: [
    {
      cause: 'TypeScript TS2345 in src/cart/useCart.ts:42: Item | undefined is not assignable to Item.',
      fix: 'Guard the lookup result before calling addItem, or make addItem accept undefined.',
      log: '> tsc --noEmit && vite build\nsrc/cart/useCart.ts:42:15 - error TS2345: Argument of type \'Item | undefined\' is not assignable to parameter of type \'Item\'.\n42     addItem(items.find((i) => i.id === id));\n                 ~~~~~~~~~~~~~~~~~~~~~~~~~~~\nFound 1 error in src/cart/useCart.ts:42\nError: Process completed with exit code 2.',
      ev: [2, 3],
      sig: "<path>/usecart.ts:<n>:<n> - error ts<n>: argument of type 'item | undefined' is not assignable to parameter of type 'item'.",
    },
    {
      cause: 'Maven compilation failed: cannot find symbol UserRepository in UserService.java:87.',
      fix: 'Add the missing import and check that the repository module is listed in pom.xml.',
      log: '[INFO] --- maven-compiler-plugin:3.11:compile ---\n[INFO] Compiling 42 source files\n[ERROR] COMPILATION ERROR\n[ERROR] /src/main/java/com/acme/UserService.java:[87,14] error: cannot find symbol\n  symbol:   class UserRepository\n  location: class UserService\n[ERROR] BUILD FAILURE',
      ev: [4, 5],
      sig: '<path>/userservice.java:[<n>,<n>] error: cannot find symbol',
    },
  ],
  NETWORK_TIMEOUT: [
    {
      cause: 'git fetch from github.com timed out after 120 s on the self-hosted runner (port 443).',
      fix: 'Retry the job; if it repeats, check the runner proxy and allow-list GitHub IP ranges.',
      log: 'Fetching the repository\n[command]/usr/bin/git fetch --depth=1 origin main\nfatal: unable to access \'https://github.com/acme/api.git/\': Failed to connect to github.com port 443 after 120004 ms: Connection timed out\nError: The process \'/usr/bin/git\' failed with exit code 128',
      ev: [3],
      sig: "fatal: unable to access '<url>': failed to connect to github.com port <n> after <n> ms: connection timed out",
    },
  ],
  DOCKER_ERROR: [
    {
      cause: 'Docker COPY failed: config/prod.yaml not found in build context; .dockerignore excludes config/.',
      fix: 'Remove config/ from .dockerignore, or copy only the files the image needs.',
      log: '#7 [build 3/6] COPY package*.json ./\n#7 DONE 0.1s\n#9 [build 5/6] COPY config/prod.yaml /app/config/\n#9 ERROR: failed to calculate checksum: "/config/prod.yaml": not found\nERROR: failed to solve: failed to compute cache key: "/config/prod.yaml" not found',
      ev: [3, 4],
      sig: '#<n> error: failed to calculate checksum: "/config/prod.yaml": not found',
    },
  ],
  DEPLOY_ERROR: [
    {
      cause: 'helm upgrade timed out waiting for deployment/api to become ready; pods crash-loop on a missing DATABASE_URL.',
      fix: 'Add DATABASE_URL to the release secret and redeploy; kubectl logs shows the startup error.',
      log: '+ helm upgrade --install api ./chart --wait --timeout 5m\nupgrade.go:142: [debug] waiting for deployment/api\nError: UPGRADE FAILED: context deadline exceeded\n+ kubectl logs deploy/api --tail=3\nKeyError: \'DATABASE_URL\'\napi-7f9c6d-x2kq 0/1 CrashLoopBackOff',
      ev: [3, 5, 6],
      sig: 'error: upgrade failed: context deadline exceeded',
    },
  ],
  OOM_KILL: [
    {
      cause: 'Training step killed with exit code 137: container memory limit 8 GiB reached at batch size 256.',
      fix: 'Lower the batch size to 128 or raise the memory limit to 16 GiB for this job.',
      log: '[train] epoch 3/20 step 1190 loss=0.409\n[train] allocating batch 256 x 3 x 512 x 512\nKilled\nProcess exited with exit code 137\n##[error]The container was OOMKilled (memory limit 8Gi)',
      ev: [3, 4, 5],
      sig: 'the container was oomkilled (memory limit <n>gi)',
    },
  ],
  CONFIG_ERROR: [
    {
      cause: 'Terraform: invalid value for region in main.tf line 14; us-east-1 must be a quoted string.',
      fix: 'Change it to region = "us-east-1" and run terraform validate before plan.',
      log: '+ terraform plan -input=false\n╷\n│ Error: Invalid reference\n│   on main.tf line 14, in provider "aws":\n│   14:   region = us-east-1\n│ A reference to a resource type must be followed by at least one attribute access.',
      ev: [3, 4, 5],
      sig: '│ error: invalid reference',
    },
  ],
  LINT_ERROR: [
    {
      cause: 'ESLint: 3 errors, react-hooks/exhaustive-deps in Dashboard.jsx; the job fails on warnings.',
      fix: 'Add the missing dependencies, or wrap the callback in useCallback.',
      log: '> eslint . --max-warnings 0\n/src/pages/Dashboard.jsx\n  41:6  error  React Hook useEffect has a missing dependency: \'load\'  react-hooks/exhaustive-deps\n✖ 3 problems (3 errors, 0 warnings)\nError: Process completed with exit code 1.',
      ev: [3, 4],
      sig: "<n>:<n> error react hook useeffect has a missing dependency: 'load' react-hooks/exhaustive-deps",
    },
  ],
  UNKNOWN: [
    {
      cause: 'The log ends without an error message; the runner may have been cancelled or lost.',
      fix: 'Re-run the job with debug logging enabled to capture the failing step.',
      log: 'Run ./scripts/integration.sh\nStarting services…\nWaiting for postgres (attempt 3/30)\n##[error]The runner has received a shutdown signal.',
      ev: [4],
      sig: 'the runner has received a shutdown signal.',
    },
  ],
};

/** 16 hex chars from a string (two FNV-1a passes), standing in for the API's SHA-256 prefix. */
export function demoSignature(text) {
  const fnv = (seed) => {
    let h = seed >>> 0;
    for (let i = 0; i < text.length; i++) {
      h ^= text.charCodeAt(i);
      h = Math.imul(h, 16777619) >>> 0;
    }
    return h.toString(16).padStart(8, '0');
  };
  return fnv(2166136261) + fnv(0x811c9dc5 ^ 0x5bd1e995);
}

const SOURCES = [['github', 46], ['jenkins', 34], ['upload', 10], ['paste', 10]];

const HAIKU = 'claude-haiku-5-5';
const SONNET = 'claude-sonnet-5-5';
// Per 1M tokens (input, output, cache read), same table as app/llm_client.py.
const PRICE = { [HAIKU]: [0.1, 0.5, 0.01], [SONNET]: [2, 10, 0.1] };
// System prompt + few-shot examples: the part of every request Claude caches.
const CACHED_PREFIX = 1450;

const round6 = (x) => Math.round(x * 1e6) / 1e6;
const callCost = (c) => {
  const [inP, outP, readP] = PRICE[c.model];
  return round6((c.input_tokens * inP + c.cache_write_tokens * inP * 1.25
    + c.cache_read_tokens * readP + c.output_tokens * outP) / 1e6);
};

const FAILED_ATTEMPTS = [
  ['timeout', 60000, 'APITimeoutError: Request timed out.'],
  ['overloaded', 420, 'OverloadedError: 529 Overloaded'],
  ['rate_limited', 160, 'RateLimitError: 429 rate_limit_error'],
];

/**
 * The model calls behind one analysis, as the API logs them: an occasional
 * failed attempt, the Haiku pass and, when escalated, the Sonnet pass. Uses its
 * own random stream (seeded by id) so the rest of the demo data is unchanged.
 */
export function demoCalls(id, timestamp, escalated, promptTokens, completionTokens) {
  const r = seededRandom(id * 7919 + 13);
  const calls = [];
  const ok = (model, tier, attempt, latency) => {
    const warm = r() < 0.9;
    const c = {
      model, tier, attempt, status: 'ok', stop_reason: 'end_turn', error: null,
      input_tokens: Math.max(150, promptTokens - CACHED_PREFIX),
      output_tokens: completionTokens,
      cache_read_tokens: warm ? CACHED_PREFIX : 0,
      cache_write_tokens: warm ? 0 : CACHED_PREFIX,
      latency_ms: latency,
    };
    return { ...c, cost_usd: callCost(c) };
  };
  if (r() < 0.06) {
    const [status, ms, error] = FAILED_ATTEMPTS[Math.floor(r() * FAILED_ATTEMPTS.length)];
    calls.push({ model: HAIKU, tier: 'fast', attempt: 1, status, error, stop_reason: null,
      input_tokens: 0, output_tokens: 0, cache_read_tokens: 0, cache_write_tokens: 0,
      latency_ms: Math.round(ms * (0.9 + r() * 0.2)), cost_usd: 0 });
  }
  calls.push(ok(HAIKU, 'fast', calls.length + 1, Math.round(650 + r() * 1400)));
  if (escalated) calls.push(ok(SONNET, 'strong', 1, Math.round(2100 + r() * 2600)));
  const end = new Date(timestamp).getTime();
  return calls.map((c, i) => ({
    id: id * 10 + i, record_id: id, purpose: 'analysis', request_id: null,
    created_at: new Date(end - 1500 * (calls.length - i)).toISOString(), ...c,
  }));
}

function evidenceOf(sc) {
  const lines = sc.log.split('\n');
  return sc.ev.map((n) => ({ line: n, text: lines[n - 1] }));
}

function makeFailure(rand, id, timestamp, category = weighted(rand, CATEGORY_WEIGHTS), job = pick(rand, DEMO_JOBS)) {
  const sc = pick(rand, SCENARIOS[category]);
  const duplicate = rand() < 0.14;
  const lowConfidence = rand() < 0.12;
  // Escalated runs end at Sonnet's confidence; some stay under 0.7 and are flagged for review.
  const confidence = lowConfidence ? 0.58 + rand() * 0.26 : 0.82 + rand() * 0.17;
  const prompt_tokens = Math.round(1600 + rand() * 1800);
  const completion_tokens = Math.round(160 + rand() * 180);
  // Escalated analyses paid for the fast pass and then the strong model.
  const model_used = lowConfidence ? SONNET : HAIKU;
  const llm_calls = duplicate ? [] : demoCalls(id, timestamp, lowConfidence, prompt_tokens, completion_tokens);
  const total = (key) => llm_calls.reduce((s, c) => s + c[key], 0);
  return {
    id,
    job_name: job,
    build_number: 100 + Math.floor(rand() * 900),
    timestamp: new Date(timestamp).toISOString(),
    category,
    root_cause: sc.cause,
    suggested_fix: sc.fix,
    confidence: Math.round(confidence * 100) / 100,
    model_used: duplicate ? 'cache' : model_used,
    prompt_tokens: total('input_tokens') + total('cache_read_tokens') + total('cache_write_tokens'),
    completion_tokens: total('output_tokens'),
    estimated_cost_usd: round6(total('cost_usd')),
    llm_calls,
    is_duplicate: duplicate,
    status: 'completed',
    source: weighted(rand, SOURCES),
    source_url: null,
    signature: demoSignature(sc.sig),
    signature_text: sc.sig,
    cleaned_log_snippet: sc.log,
    evidence: evidenceOf(sc),
  };
}

const DAY = 86_400_000;

/** About 150 failures over the last 30 days, rising slightly towards today. */
export function createDemoFailures(seed = 7, now = Date.now()) {
  const rand = seededRandom(seed);
  const failures = [];
  let id = 1;
  for (let d = 29; d >= 0; d--) {
    const perDay = Math.round(2 + rand() * 4 + (29 - d) * 0.08);
    for (let i = 0; i < perDay; i++) {
      const ts = now - d * DAY - Math.floor(rand() * DAY * 0.95);
      failures.push(makeFailure(rand, id++, ts));
    }
  }
  return failures.sort((a, b) => new Date(b.timestamp) - new Date(a.timestamp));
}

/** GET /failures with the same filters and pagination as the API. */
export function queryFailures(failures, { page = 1, page_size = 20, category, job_name, signature, source } = {}) {
  let rows = failures;
  if (category) rows = rows.filter((f) => f.category === category.toUpperCase());
  if (job_name) rows = rows.filter((f) => f.job_name.toLowerCase().includes(job_name.toLowerCase()));
  if (signature) rows = rows.filter((f) => f.signature === signature);
  if (source) rows = rows.filter((f) => f.source === source);
  const start = (page - 1) * page_size;
  return { items: rows.slice(start, start + page_size), total: rows.length, page, page_size };
}

/** GET /failures/stats/categories */
export function categoryStats(failures) {
  const counts = new Map();
  for (const f of failures) counts.set(f.category, (counts.get(f.category) || 0) + 1);
  return [...counts].map(([category, count]) => ({ category, count })).sort((a, b) => b.count - a.count);
}

/** GET /failures/stats/cost */
export function costStats(failures, now = Date.now()) {
  const d = new Date(now);
  const monthStart = Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), 1);
  const agg = (rows) => {
    const prompt_tokens = rows.reduce((s, f) => s + (f.prompt_tokens || 0), 0);
    const completion_tokens = rows.reduce((s, f) => s + (f.completion_tokens || 0), 0);
    return {
      prompt_tokens,
      completion_tokens,
      total_tokens: prompt_tokens + completion_tokens,
      cost_usd: Math.round(rows.reduce((s, f) => s + (f.estimated_cost_usd || 0), 0) * 1e6) / 1e6,
      analyzed_count: rows.length,
    };
  };
  return {
    this_month: agg(failures.filter((f) => new Date(f.timestamp).getTime() >= monthStart)),
    last_30_days: agg(failures.filter((f) => now - new Date(f.timestamp).getTime() <= 30 * DAY)),
    all_time: agg(failures),
    currency: 'USD',
  };
}

/** GET /failures/stats/trends?days=N */
export function trendStats(failures, days = 30, now = Date.now()) {
  const buckets = new Map();
  for (let i = days - 1; i >= 0; i--) {
    const date = new Date(now - i * DAY).toISOString().slice(0, 10);
    buckets.set(date, { date, count: 0, categories: {} });
  }
  for (const f of failures) {
    const b = buckets.get(f.timestamp.slice(0, 10));
    if (!b) continue;
    b.count += 1;
    b.categories[f.category] = (b.categories[f.category] || 0) + 1;
  }
  return [...buckets.values()];
}

/** GET /failures/stats/recurring: failures grouped by signature, most frequent first. */
export function recurringStats(failures, { days = 30, min_count = 2, limit = 10 } = {}, now = Date.now()) {
  const groups = new Map();
  for (const f of failures) {
    if (!f.signature || now - new Date(f.timestamp).getTime() > days * DAY) continue;
    const g = groups.get(f.signature) || [];
    g.push(f);
    groups.set(f.signature, g);
  }
  return [...groups.values()]
    .filter((rows) => rows.length >= min_count)
    .map((rows) => {
      const sorted = [...rows].sort((a, b) => new Date(b.timestamp) - new Date(a.timestamp));
      const analysed = sorted.find((r) => r.category) || sorted[0];
      return {
        signature: sorted[0].signature,
        signature_text: sorted[0].signature_text,
        category: analysed.category,
        count: rows.length,
        first_seen: sorted[sorted.length - 1].timestamp,
        last_seen: sorted[0].timestamp,
        jobs: [...new Set(sorted.map((r) => r.job_name))].slice(0, 5),
        latest_id: sorted[0].id,
        root_cause: analysed.root_cause,
        suggested_fix: analysed.suggested_fix,
      };
    })
    .sort((a, b) => b.count - a.count || new Date(b.last_seen) - new Date(a.last_seen))
    .slice(0, limit);
}

/** GET /failures/{id}: the record plus how often its cause has been seen. */
const pct = (values, q) => {
  if (!values.length) return null;
  const sorted = [...values].sort((a, b) => a - b);
  return sorted[Math.max(0, Math.ceil((q / 100) * sorted.length) - 1)];
};
const latencySummary = (values) => ({
  p50: pct(values, 50), p95: pct(values, 95), max: values.length ? Math.max(...values) : null,
});
const ratio = (part, whole) => (whole ? Math.round((part / whole) * 1e4) / 1e4 : null);

/** Same shape as GET /llm/stats. */
export function llmStats(failures, days = 7, now = Date.now()) {
  const since = now - days * DAY;
  const recent = failures.filter((f) => new Date(f.timestamp).getTime() >= since);
  const calls = recent.flatMap((f) => f.llm_calls || []);
  const perRecord = new Map();
  const statusCounts = {};
  const perModel = new Map();
  for (const c of calls) {
    statusCounts[c.status] = (statusCounts[c.status] || 0) + 1;
    perRecord.set(c.record_id, (perRecord.get(c.record_id) || 0) + c.latency_ms);
    if (!perModel.has(c.model)) perModel.set(c.model, []);
    perModel.get(c.model).push(c);
  }
  const sum = (rows, key) => rows.reduce((s, c) => s + c[key], 0);
  const okLatency = (rows) => rows.filter((c) => c.status === 'ok').map((c) => c.latency_ms);
  const errors = calls.filter((c) => c.status !== 'ok').length;
  const input = sum(calls, 'input_tokens');
  const read = sum(calls, 'cache_read_tokens');
  const write = sum(calls, 'cache_write_tokens');
  const cost = sum(calls, 'cost_usd');
  const completed = recent.filter((f) => f.status === 'completed').length;
  const dedup = recent.filter((f) => f.is_duplicate).length;
  return {
    days,
    calls: calls.length,
    analyses: perRecord.size,
    errors,
    error_rate: ratio(errors, calls.length),
    retries: calls.filter((c) => c.attempt > 1).length,
    escalations: calls.filter((c) => c.tier === 'strong' && c.attempt === 1).length,
    fallbacks: calls.filter((c) => c.tier === 'fallback' && c.attempt === 1).length,
    status_counts: statusCounts,
    call_latency_ms: latencySummary(okLatency(calls)),
    analysis_latency_ms: latencySummary([...perRecord.values()]),
    input_tokens: input,
    output_tokens: sum(calls, 'output_tokens'),
    cache_read_tokens: read,
    cache_write_tokens: write,
    prompt_cache_hit_ratio: ratio(read, input + read + write),
    cost_usd: round6(cost),
    cost_per_analysis: perRecord.size ? round6(cost / perRecord.size) : null,
    dedup_hits: dedup,
    dedup_hit_rate: ratio(dedup, completed),
    by_model: [...perModel.entries()].sort((a, b) => b[1].length - a[1].length).map(([model, rows]) => ({
      model,
      calls: rows.length,
      errors: rows.filter((c) => c.status !== 'ok').length,
      input_tokens: sum(rows, 'input_tokens'),
      output_tokens: sum(rows, 'output_tokens'),
      cache_read_tokens: sum(rows, 'cache_read_tokens'),
      cost_usd: round6(sum(rows, 'cost_usd')),
      latency_ms: latencySummary(okLatency(rows)),
    })),
  };
}

export function failureDetail(failures, id) {
  const f = failures.find((x) => x.id === id);
  if (!f) return null;
  if (!f.signature) return { ...f, recurrence: null };
  const same = failures.filter((x) => x.signature === f.signature)
    .sort((a, b) => new Date(b.timestamp) - new Date(a.timestamp));
  return {
    ...f,
    recurrence: {
      count: same.length,
      first_seen: same[same.length - 1].timestamp,
      last_seen: same[0].timestamp,
      jobs: [...new Set(same.map((x) => x.job_name))].slice(0, 5),
    },
  };
}

/** A new failure plus the WebSocket message the API would broadcast for it. */
export function makeDemoEvent(rand, id, now = Date.now()) {
  const failure = makeFailure(rand, id, now);
  const message = {
    type: 'analysis_complete',
    record_id: id,
    job_name: failure.job_name,
    build_number: failure.build_number,
    category: failure.category,
    confidence: failure.confidence,
    root_cause: failure.root_cause,
    suggested_fix: failure.suggested_fix,
    model_used: failure.model_used,
    estimated_cost_usd: failure.estimated_cost_usd,
    is_duplicate: failure.is_duplicate,
    timestamp: failure.timestamp,
  };
  return { failure, message };
}

/**
 * Simulated GitHub Actions import for demo mode: a few failed jobs for the
 * repo, shaped like records the API creates (source "github", no id yet).
 */
export function makeDemoImport(fullName, count = 2, now = Date.now()) {
  const rand = seededRandom([...fullName].reduce((h, c) => (h * 31 + c.charCodeAt(0)) >>> 0, 7) + Math.floor(now / 60000));
  const jobs = ['test', 'build', 'lint', 'deploy'];
  return Array.from({ length: count }, (_, i) => {
    const f = makeFailure(rand, 0, now - i * 7 * 60_000);
    const { id, ...rest } = f;
    return {
      ...rest,
      job_name: `${fullName} · CI / ${pick(rand, jobs)}`,
      build_number: 200 + Math.floor(rand() * 300),
      source: 'github',
      is_duplicate: false,
    };
  });
}

// ---------------------------------------------------------------------------
// Simulated analysis for the "Analyse a log" dialog in demo mode
// ---------------------------------------------------------------------------

const RULES = [
  [/ERESOLVE|peer dep|could not resolve|ResolutionImpossible|version solving failed/i, 'DEPENDENCY_ERROR'],
  [/exit code 137|OOMKilled|out of memory|MemoryError|heap out of memory/i, 'OOM_KILL'],
  [/COPY failed|docker build|failed to solve|Dockerfile/i, 'DOCKER_ERROR'],
  [/timed? ?out|ETIMEDOUT|ECONNRESET|Could not resolve host|connection refused/i, 'NETWORK_TIMEOUT'],
  [/AssertionError|FAILED tests?|Tests? failed|expected .* (got|received)/i, 'TEST_FAILURE'],
  [/helm|kubectl|rollout|CrashLoopBackOff|deploy(ment)? failed/i, 'DEPLOY_ERROR'],
  [/terraform|invalid (value|syntax)|yaml|config/i, 'CONFIG_ERROR'],
  [/eslint|flake8|ruff|lint/i, 'LINT_ERROR'],
  [/error TS\d+|cannot find symbol|compilation failed|SyntaxError|undefined reference/i, 'BUILD_ERROR'],
];

const EVIDENCE = /error|err!|fail|exception|killed|denied|timed? ?out|not found|cannot|invalid|exit code/i;

/**
 * Picks a category with simple keyword rules and returns the lines that
 * matched, the way the real pipeline shows the log lines it used.
 */
export function diagnoseDemoLog(text) {
  const lines = String(text || '').split(/\r?\n/);
  const evidence = [];
  lines.forEach((line, i) => {
    if (EVIDENCE.test(line) && line.trim()) evidence.push({ line: i + 1, text: line.trim() });
  });
  const joined = lines.join('\n');
  const rule = RULES.find(([re]) => re.test(joined));
  const category = rule ? rule[1] : 'UNKNOWN';
  const { cause: root_cause, fix: suggested_fix } = SCENARIOS[category][0];
  const confidence = rule ? Math.min(0.96, 0.78 + evidence.length * 0.03) : 0.42;
  const first = evidence[0]?.text.toLowerCase().replace(/\d+/g, '<n>').replace(/\s+/g, ' ');
  return {
    category, root_cause, suggested_fix,
    confidence: Math.round(confidence * 100) / 100,
    evidence: evidence.slice(0, 6),
    lineCount: lines.length,
    signature: first ? demoSignature(first) : null,
    signature_text: first || null,
  };
}

export const SAMPLE_LOGS = {
  'npm peer conflict': `[2026-12-20 10:14:02] Started by GitHub push to main
[Pipeline] node
+ npm ci
npm WARN deprecated inflight@1.0.6: This module is not supported
npm ERR! code ERESOLVE
npm ERR! ERESOLVE could not resolve
npm ERR! While resolving: web-checkout@2.4.0
npm ERR! Found: react@18.3.1
npm ERR! Could not resolve dependency:
npm ERR! peer react@"^17.0.0" from react-router-dom@5.3.4
[Pipeline] }
ERROR: script returned exit code 1
Finished: FAILURE`,
  'Out of memory': `[train] epoch 3/20 step 1180 loss=0.412
[train] epoch 3/20 step 1190 loss=0.409
[train] allocating batch 256 x 3 x 512 x 512
Killed
Process exited with exit code 137
##[error]The container was OOMKilled (memory limit 8Gi)
Finished: FAILURE`,
  'Docker COPY failed': `#7 [build 3/6] COPY package*.json ./
#7 DONE 0.1s
#9 [build 5/6] COPY config/prod.yaml /app/config/
#9 ERROR: failed to calculate checksum: "/config/prod.yaml": not found
------
 > [build 5/6] COPY config/prod.yaml /app/config/:
------
ERROR: failed to solve: failed to compute cache key: "/config/prod.yaml" not found
Error: Process completed with exit code 1.`,
};

export const DEMO_CATEGORIES = CATEGORIES;

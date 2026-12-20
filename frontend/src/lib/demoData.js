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

/** Root causes and fixes per category; {job} is filled in. */
const SCENARIOS = {
  DEPENDENCY_ERROR: [
    ['npm ERESOLVE: react-router-dom@5.3.4 needs react@^17, the lockfile has react@18.3.1.', 'Upgrade react-router-dom to 6.x, or pin react to 17 until the router is migrated.'],
    ['pip could not resolve numpy: pandas 2.2 needs numpy>=1.26, requirements pin numpy==1.24.', 'Relax the numpy pin to >=1.26,<2 and regenerate the lock file.'],
  ],
  TEST_FAILURE: [
    ['test_payment_retry timed out after 30 s waiting for the mocked gateway; the retry backoff now exceeds the test timeout.', 'Patch the backoff in the test, or raise the timeout for this test only.'],
    ['AssertionError in test_invoice_totals: expected 1180.00, got 1179.99 after the rounding change.', 'Round with Decimal and ROUND_HALF_UP in calculate_total, as before the refactor.'],
  ],
  BUILD_ERROR: [
    ['TypeScript TS2345 in src/cart/useCart.ts:42: Item | undefined is not assignable to Item.', 'Guard the lookup result before calling addItem, or make addItem accept undefined.'],
    ['Maven compilation failed: cannot find symbol UserRepository in UserService.java:87.', 'Add the missing import and check that the repository module is listed in pom.xml.'],
  ],
  NETWORK_TIMEOUT: [
    ['git fetch from github.com timed out after 120 s on the self-hosted runner (port 443).', 'Retry the job; if it repeats, check the runner proxy and allow-list GitHub IP ranges.'],
  ],
  DOCKER_ERROR: [
    ['Docker COPY failed: config/prod.yaml not found in build context; .dockerignore excludes config/.', 'Remove config/ from .dockerignore, or copy only the files the image needs.'],
  ],
  DEPLOY_ERROR: [
    ['helm upgrade timed out waiting for deployment/api to become ready; pods crash-loop on a missing DATABASE_URL.', 'Add DATABASE_URL to the release secret and redeploy; kubectl logs shows the startup error.'],
  ],
  OOM_KILL: [
    ['Training step killed with exit code 137: container memory limit 8 GiB reached at batch size 256.', 'Lower the batch size to 128 or raise the memory limit to 16 GiB for this job.'],
  ],
  CONFIG_ERROR: [
    ['Terraform: invalid value for region in main.tf line 14; us-east-1 must be a quoted string.', 'Change it to region = "us-east-1" and run terraform validate before plan.'],
  ],
  LINT_ERROR: [
    ['ESLint: 3 errors, react-hooks/exhaustive-deps in Dashboard.jsx; the job fails on warnings.', 'Add the missing dependencies, or wrap the callback in useCallback.'],
  ],
  UNKNOWN: [
    ['The log ends without an error message; the runner may have been cancelled or lost.', 'Re-run the job with debug logging enabled to capture the failing step.'],
  ],
};

const HAIKU = 'claude-haiku-5-5';
const SONNET = 'claude-sonnet-5-5';
// Per 1M tokens, same table as app/llm_client.py.
const PRICE = { [HAIKU]: [0.1, 0.5], [SONNET]: [2, 10] };

const cost = (model, inTok, outTok) => (inTok * PRICE[model][0] + outTok * PRICE[model][1]) / 1e6;

function makeFailure(rand, id, timestamp, category = weighted(rand, CATEGORY_WEIGHTS), job = pick(rand, DEMO_JOBS)) {
  const [root_cause, suggested_fix] = pick(rand, SCENARIOS[category]);
  const duplicate = rand() < 0.14;
  const lowConfidence = rand() < 0.12;
  // Escalated runs end at Sonnet's confidence; some stay under 0.7 and are flagged for review.
  const confidence = lowConfidence ? 0.58 + rand() * 0.26 : 0.82 + rand() * 0.17;
  const prompt_tokens = Math.round(1600 + rand() * 1800);
  const completion_tokens = Math.round(160 + rand() * 180);
  // Escalated analyses paid for the fast pass and then the strong model.
  const model_used = lowConfidence ? SONNET : HAIKU;
  const estimated_cost_usd = duplicate
    ? 0
    : lowConfidence
      ? cost(HAIKU, prompt_tokens, completion_tokens) + cost(SONNET, prompt_tokens, completion_tokens)
      : cost(HAIKU, prompt_tokens, completion_tokens);
  return {
    id,
    job_name: job,
    build_number: 100 + Math.floor(rand() * 900),
    timestamp: new Date(timestamp).toISOString(),
    category,
    root_cause,
    suggested_fix,
    confidence: Math.round(confidence * 100) / 100,
    model_used: duplicate ? 'cache' : model_used,
    prompt_tokens: duplicate ? 0 : prompt_tokens,
    completion_tokens: duplicate ? 0 : completion_tokens,
    estimated_cost_usd: Math.round(estimated_cost_usd * 1e6) / 1e6,
    is_duplicate: duplicate,
    status: 'completed',
    cleaned_log_snippet: null,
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
export function queryFailures(failures, { page = 1, page_size = 20, category, job_name } = {}) {
  let rows = failures;
  if (category) rows = rows.filter((f) => f.category === category.toUpperCase());
  if (job_name) rows = rows.filter((f) => f.job_name.toLowerCase().includes(job_name.toLowerCase()));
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
  const [root_cause, suggested_fix] = SCENARIOS[category][0];
  const confidence = rule ? Math.min(0.96, 0.78 + evidence.length * 0.03) : 0.42;
  return { category, root_cause, suggested_fix, confidence: Math.round(confidence * 100) / 100, evidence: evidence.slice(0, 6), lineCount: lines.length };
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

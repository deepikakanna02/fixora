# Eval set

40 CI/CD failures with a known cause, used to measure fixora's analysis.

| Source | Cases | What it is |
|---|---|---|
| `real` | 1 | Captured from this repository's own failed GitHub Actions run (21 Oct 2026) |
| `sample` | 6 | The original sample logs in `tests/sample_logs/` |
| `reconstructed` | 33 | Written in the exact output format of the named tool (tsc, cargo, go, gradle, jest, cypress, npm, poetry, maven, docker buildx, kubectl, helm, terraform, ruff, mypy, eslint…), each with a single known cause |

Every one of the 10 categories is covered. Six cases are marked `hard`. Four of them carry a misleading keyword: "timeout" in a test name, a network retry that recovered, Cypress reporting a missing element as "Timed out", and a Docker build failing only because a test inside it failed. The other two (an AWS vCPU quota and a NumPy 2 binary mismatch) carry none of the usual keywords.

## What is graded

For each case, `cases.json` gives:

- `expected_category` (plus `also_acceptable` where two answers are defensible)
- `key_facts`: what a correct root cause must mention (`a|b` accepts either)
- `key_line`: the log line that shows the cause

From these the harness reports:

| Metric | Meaning |
|---|---|
| Category accuracy | Overall and split by difficulty |
| Key-fact recall | Share of key facts mentioned in the root cause or fix |
| Evidence hit rate | A cited line, after grounding, is the cause line |
| Key-line retention | Log cleaning kept the cause line (no model involved) |
| Latency | p50 and p95 per analysis, retries included |
| Cost | Cost per analysis and in total; share escalated to the strong model |

## Running it

```bash
python -m evals.run                              # keyword baseline, offline, free (what CI runs)
python -m evals.run --mode live --yes            # real Claude calls (about $0.05 for all 40)
python -m evals.run --mode live --yes --record   # ...and save the answers to evals/recordings/
python -m evals.run --mode replay                # grade saved answers again, free
```

Results are written to `evals/results/<mode>.json` and `.md`. In CI they also appear in the job summary.

Once recordings exist, CI grades them on every PR at no cost. A recording made with an older prompt or model is flagged as stale, using `ANALYSIS_VERSION`, a hash of the prompt, schema and models.

## Keyword baseline (offline)

| Metric | Value |
|---|---|
| Category accuracy | 85% (standard 34/34, hard 0/6) |
| Key-fact recall | 58% |
| Evidence cites the cause line | 95% |
| Cause line survives cleaning | 100% |
| Real prompt size | ~1,535 tokens, estimated at ~$0.0003 per analysis on Haiku 5.5 |

The baseline is a floor, not a competitor. It shares vocabulary with the cases, which were written alongside it, so its 34/34 on standard cases flatters it. Two of its numbers are tuned:

- The keyword rules for fallback evidence were extended after seeing misses on this set.
- The 95% evidence figure is therefore optimistic.

The hard cases and key-fact recall are where it falls short and the model is expected to earn its cost.

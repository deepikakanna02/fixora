"""
Eval harness for fixora's failure analysis.

    python -m evals.run                               # keyword baseline, offline (CI)
    python -m evals.run --mode live --yes             # real Claude calls: costs money
    python -m evals.run --mode live --yes --record    # ...and save the answers
    python -m evals.run --mode replay                 # grade saved answers, no API calls

For every case in evals/cases.json it checks:
  * category       - matches expected_category (or an also_acceptable one)
  * key facts      - each fact is mentioned in root_cause or suggested_fix
  * evidence       - a cited line (after grounding) contains the case's key line
  * retention      - the key line survives log cleaning (no model involved)
and records latency, tokens and cost. Results go to evals/results/<mode>.json
and .md, and to the GitHub Actions job summary when run in CI.
"""
import argparse
import asyncio
import json
import math
import os
import sys
import time
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from app.evidence import ground_evidence
from app.llm_client import (
    ANALYSIS_VERSION,
    CLAUDE_FAST_MODEL,
    COST_PER_1M,
    LLMClient,
)
from app.log_processor import LogProcessor
from app.prompts import build_prompt
from evals import heuristic

ROOT = Path(__file__).resolve().parent.parent
CASES_PATH = ROOT / "evals" / "cases.json"
RECORDINGS = ROOT / "evals" / "recordings"
RESULTS = ROOT / "evals" / "results"
CHARS_PER_TOKEN = 3.5      # rough, for the offline cost estimate only
EST_OUTPUT_TOKENS = 300


def load_cases(path: Path = CASES_PATH) -> list[dict]:
    return json.loads(path.read_text(encoding="utf-8"))["cases"]


def mentions(fact: str, text: str) -> bool:
    """'a|b' is satisfied by either alternative, case-insensitively."""
    text = text.lower()
    return any(alt.strip().lower() in text for alt in fact.split("|"))


def grade(case: dict, answer: dict, cleaned: str) -> dict:
    accepted = {case["expected_category"], *case.get("also_acceptable", [])}
    prose = f"{answer.get('root_cause', '')}\n{answer.get('suggested_fix', '')}"
    missing = [f for f in case["key_facts"] if not mentions(f, prose)]
    keys = [k.strip().lower() for k in case["key_line"].split("|")]
    cited = ground_evidence(cleaned, answer.get("evidence_lines") or [])
    return {
        "category_ok": answer.get("category") in accepted,
        "facts_covered": len(case["key_facts"]) - len(missing),
        "facts_total": len(case["key_facts"]),
        "facts_missing": missing,
        "evidence_hit": any(k in e["text"].lower() for e in cited for k in keys),
        # The first key line is the cause itself; cleaning must never drop it.
        "key_line_retained": keys[0] in cleaned.lower(),
    }


def percentile(values: list[float], q: float) -> Optional[float]:
    if not values:
        return None
    ordered = sorted(values)
    return round(ordered[max(0, math.ceil(q / 100 * len(ordered)) - 1)], 1)


def estimated_cost(cleaned: str) -> tuple[int, float]:
    """Prompt size of the real request and its Haiku price, without calling it."""
    system, messages = build_prompt(cleaned)
    chars = len(system) + sum(
        len(m["content"]) if isinstance(m["content"], str)
        else sum(len(b["text"]) for b in m["content"]) for m in messages)
    tokens = int(chars / CHARS_PER_TOKEN)
    price = COST_PER_1M[CLAUDE_FAST_MODEL]
    return tokens, (tokens * price["input"] + EST_OUTPUT_TOKENS * price["output"]) / 1_000_000


async def run_case(case: dict, mode: str, record: bool) -> dict:
    raw = (ROOT / case["file"]).read_text(encoding="utf-8")
    started = time.perf_counter()
    cleaned = LogProcessor.process(raw)
    result = {"id": case["id"], "source": case["source"], "difficulty": case.get("difficulty", "standard"),
              "expected": case["expected_category"],
              "got": None, "model": None, "error": None, "stale": False, "calls": 0,
              "input_tokens": 0, "output_tokens": 0, "cache_read_tokens": 0, "cost_usd": 0.0,
              "escalated": False}

    if mode == "heuristic":
        answer = heuristic.analyse(cleaned)
        result["latency_ms"] = round((time.perf_counter() - started) * 1000, 2)
        result["est_prompt_tokens"], result["est_cost_usd"] = estimated_cost(cleaned)
        result["model"] = "keyword-baseline"
    elif mode == "replay":
        path = RECORDINGS / f"{case['id']}.json"
        if not path.exists():
            result["error"] = "no recording"
            return result
        saved = json.loads(path.read_text(encoding="utf-8"))
        answer = saved["analysis"]
        result.update({k: saved[k] for k in ("latency_ms", "model", "calls", "input_tokens",
                                             "output_tokens", "cache_read_tokens", "cost_usd",
                                             "escalated") if k in saved})
        result["stale"] = saved.get("analysis_version") != ANALYSIS_VERSION
    else:
        llm = LLMClient()
        try:
            analysis, model, _p, _c, cost = await llm.analyze(cleaned, job_name=case["id"])
        except Exception as exc:  # graded as a miss, reported as an error
            result.update(error=f"{type(exc).__name__}: {exc}"[:300], calls=len(llm.calls),
                          latency_ms=round((time.perf_counter() - started) * 1000, 1))
            return result
        answer = analysis.model_dump(mode="json")
        result.update(
            latency_ms=round((time.perf_counter() - started) * 1000, 1),
            model=model, calls=len(llm.calls), cost_usd=cost,
            input_tokens=sum(c.input_tokens for c in llm.calls),
            output_tokens=sum(c.output_tokens for c in llm.calls),
            cache_read_tokens=sum(c.cache_read_tokens for c in llm.calls),
            escalated=any(c.tier != "fast" for c in llm.calls),
        )
        if record:
            RECORDINGS.mkdir(parents=True, exist_ok=True)
            saved = {"case": case["id"], "analysis_version": ANALYSIS_VERSION,
                     "recorded_at": datetime.now(timezone.utc).isoformat(),
                     "analysis": answer, "llm_calls": [asdict(c) for c in llm.calls],
                     **{k: result[k] for k in ("latency_ms", "model", "calls", "input_tokens",
                                               "output_tokens", "cache_read_tokens", "cost_usd",
                                               "escalated")}}
            (RECORDINGS / f"{case['id']}.json").write_text(json.dumps(saved, indent=2) + "\n",
                                                           encoding="utf-8")

    result["got"] = answer.get("category")
    result["confidence"] = answer.get("confidence")
    result["root_cause"] = answer.get("root_cause", "")[:300]
    result.update(grade(case, answer, cleaned))
    return result


def summarise(mode: str, results: list[dict]) -> dict:
    n = len(results)
    graded = [r for r in results if r["got"] is not None]
    by_cat: dict[str, list[int]] = {}
    for r in results:
        ok, total = by_cat.setdefault(r["expected"], [0, 0])
        by_cat[r["expected"]] = [ok + bool(r.get("category_ok")), total + 1]
    facts_cov = sum(r.get("facts_covered", 0) for r in results)
    facts_tot = sum(r.get("facts_total", 0) for r in graded) or 1
    latencies = [r["latency_ms"] for r in results if r.get("latency_ms") is not None]
    costs = [r["cost_usd"] for r in graded]
    summary = {
        "mode": mode,
        "analysis_version": ANALYSIS_VERSION,
        "ran_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "cases": n,
        "errors": sum(1 for r in results if r["error"]),
        "stale_recordings": sum(1 for r in results if r["stale"]),
        "accuracy": round(sum(1 for r in results if r.get("category_ok")) / n, 4) if n else 0,
        "accuracy_by_category": {k: f"{ok}/{tot}" for k, (ok, tot) in sorted(by_cat.items())},
        "accuracy_by_difficulty": {
            d: f"{sum(1 for r in results if r['difficulty'] == d and r.get('category_ok'))}"
               f"/{sum(1 for r in results if r['difficulty'] == d)}"
            for d in sorted({r["difficulty"] for r in results})},
        "key_fact_recall": round(facts_cov / facts_tot, 4),
        "evidence_hit_rate": round(sum(1 for r in results if r.get("evidence_hit")) / n, 4) if n else 0,
        "key_line_retention": round(sum(1 for r in results if r.get("key_line_retained")) / n, 4) if n else 0,
        "latency_ms": {"p50": percentile(latencies, 50), "p95": percentile(latencies, 95),
                       "max": max(latencies) if latencies else None},
        "cost_per_analysis_usd": round(sum(costs) / len(costs), 6) if costs and mode != "heuristic" else None,
        "total_cost_usd": round(sum(costs), 6) if mode != "heuristic" else 0.0,
        "escalation_rate": round(sum(1 for r in graded if r["escalated"]) / len(graded), 4) if graded and mode != "heuristic" else None,
        "misclassified": [{"id": r["id"], "expected": r["expected"], "got": r["got"]}
                          for r in results if not r.get("category_ok")],
    }
    if mode == "heuristic":
        est = [r["est_cost_usd"] for r in results]
        summary["estimated_live"] = {
            "model": CLAUDE_FAST_MODEL,
            "prompt_tokens_p50": percentile([r["est_prompt_tokens"] for r in results], 50),
            "cost_per_analysis_usd": round(sum(est) / len(est), 6),
            "note": f"~{CHARS_PER_TOKEN} chars/token, {EST_OUTPUT_TOKENS} output tokens, no prompt caching",
        }
    return summary


def _pct(x: Optional[float]) -> str:
    return "n/a" if x is None else f"{x * 100:.1f}%"


def to_markdown(summary: dict, results: list[dict]) -> str:
    s = summary
    lines = [
        f"## fixora eval: {s['mode']} ({s['cases']} cases)",
        "",
        "| Metric | Value |",
        "|---|---|",
        f"| Category accuracy | {_pct(s['accuracy'])} "
        f"({', '.join(f'{d} {v}' for d, v in s['accuracy_by_difficulty'].items())}) |",
        f"| Key-fact recall | {_pct(s['key_fact_recall'])} |",
        f"| Evidence cites the key line | {_pct(s['evidence_hit_rate'])} |",
        f"| Key line survives log cleaning | {_pct(s['key_line_retention'])} |",
        f"| Latency p50 / p95 | {s['latency_ms']['p50']} / {s['latency_ms']['p95']} ms |",
    ]
    if s["mode"] == "heuristic":
        e = s["estimated_live"]
        lines.append(f"| Estimated {e['model']} cost per analysis | ${e['cost_per_analysis_usd']:.5f} "
                     f"(prompt ~{e['prompt_tokens_p50']:.0f} tokens) |")
    else:
        lines += [f"| Cost per analysis | ${s['cost_per_analysis_usd'] or 0:.5f} |",
                  f"| Total cost | ${s['total_cost_usd']:.4f} |",
                  f"| Escalated to the strong model | {_pct(s['escalation_rate'])} |"]
    if s["errors"]:
        lines.append(f"| Errors | {s['errors']} |")
    if s["stale_recordings"]:
        lines.append(f"| Recordings from an older prompt | {s['stale_recordings']} |")
    lines += ["", "| Case | Source | Expected | Got | Facts | Evidence |", "|---|---|---|---|---|---|"]
    results = sorted(results, key=lambda r: (r["difficulty"] != "hard", r["id"]))
    for r in results:
        mark = "✅" if r.get("category_ok") else "❌"
        facts = f"{r.get('facts_covered', 0)}/{r.get('facts_total', 0)}" if r["got"] else "-"
        ev = "✅" if r.get("evidence_hit") else "❌"
        got = r["got"] or f"error: {r['error']}"
        name = f"{r['id']} (hard)" if r["difficulty"] == "hard" else r["id"]
        lines.append(f"| {name} | {r['source']} | {r['expected']} | {mark} {got} | {facts} | {ev} |")
    return "\n".join(lines) + "\n"


async def run(mode: str = "heuristic", record: bool = False, concurrency: int = 4,
              only: Optional[list[str]] = None, cases_path: Path = CASES_PATH) -> tuple[dict, list[dict]]:
    cases = [c for c in load_cases(cases_path) if not only or c["id"] in only]
    gate = asyncio.Semaphore(concurrency)

    async def one(case):
        async with gate:
            return await run_case(case, mode, record)

    results = await asyncio.gather(*(one(c) for c in cases))
    return summarise(mode, results), list(results)


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--mode", choices=["heuristic", "live", "replay"], default="heuristic")
    ap.add_argument("--yes", action="store_true", help="confirm that a live run calls the paid API")
    ap.add_argument("--record", action="store_true", help="live: save answers to evals/recordings")
    ap.add_argument("--concurrency", type=int, default=4)
    ap.add_argument("--case", action="append", dest="only", help="run only this case id (repeatable)")
    ap.add_argument("--min-accuracy", type=float)
    ap.add_argument("--min-evidence", type=float)
    ap.add_argument("--min-retention", type=float)
    ap.add_argument("--mock", action="store_true", help=argparse.SUPPRESS)  # old flag = heuristic
    args = ap.parse_args(argv)

    if args.mode == "live" and not args.yes:
        n = len([c for c in load_cases() if not args.only or c["id"] in args.only])
        print(f"A live run makes about {n}-{2 * n} paid API calls ({CLAUDE_FAST_MODEL}, "
              f"escalating to the strong model when unsure). Re-run with --yes to proceed.")
        return 2

    summary, results = asyncio.run(run(args.mode, args.record, args.concurrency, args.only))
    RESULTS.mkdir(parents=True, exist_ok=True)
    (RESULTS / f"{args.mode}.json").write_text(
        json.dumps({"summary": summary, "results": results}, indent=2) + "\n", encoding="utf-8")
    md = to_markdown(summary, results)
    (RESULTS / f"{args.mode}.md").write_text(md, encoding="utf-8")
    if os.getenv("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as fh:
            fh.write(md + "\n")
    print(md)

    failures = []
    for name, actual, floor in (("accuracy", summary["accuracy"], args.min_accuracy),
                                ("evidence", summary["evidence_hit_rate"], args.min_evidence),
                                ("retention", summary["key_line_retention"], args.min_retention)):
        if floor is not None and actual < floor:
            failures.append(f"{name} {actual:.3f} < {floor}")
    if failures:
        print("FAILED: " + "; ".join(failures), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

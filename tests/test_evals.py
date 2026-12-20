"""The eval set itself: the manifest is valid, every case's cause survives
log cleaning, and the harness grades and reports correctly."""
import json
from collections import Counter
from pathlib import Path

import pytest

from app.log_processor import LogProcessor
from app.models import FailureCategory
from evals import run as ev

CASES = ev.load_cases()
ROOT = Path(__file__).resolve().parent.parent


def test_manifest_is_valid():
    assert len(CASES) >= 20
    ids = [c["id"] for c in CASES]
    assert len(ids) == len(set(ids))
    valid = {c.value for c in FailureCategory}
    for case in CASES:
        assert case["expected_category"] in valid, case["id"]
        assert set(case.get("also_acceptable", [])) <= valid, case["id"]
        assert case["key_facts"] and case["key_line"], case["id"]
        assert case["source"] in {"real", "sample", "reconstructed"}
    # Every category is covered by at least one case.
    assert set(Counter(c["expected_category"] for c in CASES)) == valid


@pytest.mark.parametrize("case", CASES, ids=[c["id"] for c in CASES])
def test_cause_line_survives_log_cleaning(case):
    raw = (ROOT / case["file"]).read_text(encoding="utf-8")
    alternatives = [k.lower() for k in case["key_line"].split("|")]
    assert all(a in raw.lower() for a in alternatives)
    assert alternatives[0] in LogProcessor.process(raw).lower()


def test_grade_checks_category_facts_and_evidence():
    case = {"expected_category": "BUILD_ERROR", "also_acceptable": ["LINT_ERROR"],
            "key_facts": ["UserRepository", "import|classpath"], "key_line": "cannot find symbol|missing"}
    cleaned = "compiling\nerror: cannot find symbol UserRepository\nBUILD FAILURE"
    answer = {"category": "LINT_ERROR", "root_cause": "UserRepository is missing.",
              "suggested_fix": "Add the import.", "evidence_lines": [2, 99]}
    g = ev.grade(case, answer, cleaned)
    assert g["category_ok"] and g["evidence_hit"] and g["key_line_retained"]
    assert (g["facts_covered"], g["facts_total"]) == (2, 2)
    g = ev.grade(case, {**answer, "category": "TEST_FAILURE", "suggested_fix": "",
                        "evidence_lines": [3]}, cleaned)
    assert not g["category_ok"] and not g["evidence_hit"] and g["facts_missing"] == ["import|classpath"]


async def test_heuristic_run_reports_every_metric():
    summary, results = await ev.run("heuristic", only=["sample-npm-oom", "hard-jest-timeout-name"])
    assert summary["cases"] == 2 and len(results) == 2
    assert summary["accuracy_by_difficulty"] == {"hard": "0/1", "standard": "1/1"}
    assert summary["estimated_live"]["cost_per_analysis_usd"] > 0
    assert "| Category accuracy |" in ev.to_markdown(summary, results)


async def test_replay_grades_recordings_and_flags_stale_ones(tmp_path, monkeypatch):
    monkeypatch.setattr(ev, "RECORDINGS", tmp_path)
    (tmp_path / "sample-npm-oom.json").write_text(json.dumps({
        "analysis_version": "older", "model": "claude-haiku-5-5", "latency_ms": 1500.0,
        "calls": 1, "cost_usd": 0.0003, "escalated": False,
        "analysis": {"category": "OOM_KILL", "root_cause": "The Node heap ran out of memory.",
                     "suggested_fix": "Raise --max-old-space-size.", "confidence": 0.95,
                     "evidence_lines": []}}))
    summary, results = await ev.run("replay", only=["sample-npm-oom", "sample-curl-timeout"])
    by_id = {r["id"]: r for r in results}
    assert by_id["sample-npm-oom"]["category_ok"] and by_id["sample-npm-oom"]["stale"]
    assert by_id["sample-curl-timeout"]["error"] == "no recording"
    assert summary["stale_recordings"] == 1 and summary["cost_per_analysis_usd"] == 0.0003


def test_live_run_needs_explicit_confirmation(capsys):
    assert ev.main(["--mode", "live"]) == 2
    assert "--yes" in capsys.readouterr().out

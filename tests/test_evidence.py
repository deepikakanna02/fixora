"""Evidence lines and failure signatures (app/evidence.py)."""
from pathlib import Path

import pytest

from app.evidence import (
    failure_signature,
    ground_evidence,
    keyword_evidence,
    normalise,
    number_lines,
    primary_error_line,
)
from app.log_processor import LogProcessor

LOGS = Path(__file__).parent / "sample_logs"


def test_number_lines_is_one_based_and_aligned():
    out = number_lines("a\nb\nc").split("\n")
    assert out == ["   1 | a", "   2 | b", "   3 | c"]


def test_ground_evidence_drops_made_up_and_blank_lines():
    text = "ok\n\nERROR: boom\nmore"
    ev = ground_evidence(text, [3, 99, 0, -1, 2, "x", 3])
    assert ev == [{"line": 3, "text": "ERROR: boom"}]


def test_ground_evidence_keeps_log_order_and_caps():
    text = "\n".join(f"error {i}" for i in range(1, 30))
    ev = ground_evidence(text, [20, 3, 11, 1, 5, 7, 9, 13, 15, 17], limit=4)
    assert [e["line"] for e in ev] == [1, 3, 5, 7]


def test_keyword_evidence_prefers_specific_errors_over_summaries():
    text = "\n".join([
        "[INFO] Compiling",
        "[ERROR] /src/App.java:[3,1] error: cannot find symbol",
        "[INFO] 1 error",
        "[ERROR] BUILD FAILURE",
        "Process exited with code 1",
    ])
    ev = keyword_evidence(text, limit=1)
    assert ev[0]["line"] == 2


def test_primary_error_line_skips_generic_summary():
    text = "ERROR: BUILD FAILURE\nnpm ERR! code ERESOLVE\nProcess completed with exit code 1"
    assert primary_error_line(text) == "npm ERR! code ERESOLVE"


def test_primary_error_line_none_for_clean_log():
    assert primary_error_line("all good\nDone in 3s") is None
    assert failure_signature("all good") == (None, None)


@pytest.mark.parametrize("a, b", [
    # Same cause, different build: paths, line numbers and hashes change.
    ("[ERROR] /workspace/src/main/java/com/x/UserService.java:[87,14] error: cannot find symbol",
     "[ERROR] /home/runner/work/x/src/main/java/com/x/UserService.java:[91,3] error: cannot find symbol"),
    ("ERROR: failed to solve: exit code: 1 (sha 3f9a2bc1d77)",
     "ERROR: failed to solve: exit code: 2 (sha 9e1c03aa4f2)"),
    ("curl: (28) Failed to connect to dl.google.com port 443 after 130012 ms: Connection timed out",
     "curl: (28) Failed to connect to dl.google.com port 443 after 129877 ms: Connection timed out"),
])
def test_signature_is_stable_across_runs(a, b):
    assert failure_signature(a)[0] == failure_signature(b)[0]


def test_signature_separates_different_causes():
    a = failure_signature("error: cannot find symbol UserRepository")[0]
    b = failure_signature("FATAL ERROR: JavaScript heap out of memory")[0]
    assert a != b


def test_keyword_evidence_skips_summaries_when_specific_lines_exist():
    text = "[ERROR] /a/b/c/App.java:[3,1] cannot find symbol\n[INFO] 2 errors\n[ERROR] BUILD FAILURE"
    assert [e["line"] for e in keyword_evidence(text)] == [1]
    # ...but keeps them when nothing better exists.
    assert keyword_evidence("[ERROR] BUILD FAILURE") == [{"line": 1, "text": "[ERROR] BUILD FAILURE"}]


def test_normalise_strips_pytest_failure_prefix():
    assert normalise("E       AssertionError: assert 1 == 2") == "assertionerror: assert <n> == <n>"


def test_normalise_hides_urls_and_keeps_file_name():
    out = normalise("npm ERR! 404 Not Found - GET https://registry.npmjs.org/@acme%2fui")
    assert "<url>" in out and "registry" not in out
    assert normalise("/a/b/c/Main.java:12: error") == "<path>/main.java:<n>: error"


@pytest.mark.parametrize("log_file", sorted(p.name for p in LOGS.glob("*.log")))
def test_every_sample_log_gets_a_signature_and_evidence(log_file):
    text = LogProcessor.process((LOGS / log_file).read_text(encoding="utf-8"))
    sig, sig_text = failure_signature(text)
    assert sig and len(sig) == 16 and sig_text
    assert keyword_evidence(text), log_file

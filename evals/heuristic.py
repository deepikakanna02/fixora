"""
Keyword baseline: what a regex classifier gets without any model.

It labels the log's primary error line (the line fixora fingerprints) with
the first matching rule, then falls back to the first matching line anywhere.
The rules are generic tool vocabulary, not tuned to individual eval cases.
Its scores are the floor the LLM has to beat, and they let CI exercise the
whole harness offline.
"""
import re
from typing import Optional

from app.evidence import keyword_evidence, primary_error_line

RULES = [
    ("OOM_KILL", r"out ?of ?memory|oomkilled|heap (space|limit)|exit code 137|cannot allocate memory"),
    ("NETWORK_TIMEOUT", r"timed out|i/o timeout|\btimeout\b|could not resolve host|connection (refused|reset)"
                        r"|name resolution|econnreset|etimedout|max retries exceeded|tls handshake"),
    ("DEPENDENCY_ERROR", r"eresolve|could not resolve dependenc|no matching distribution|could not find a version"
                         r"|version solving failed|conflicting dependencies|resolutionimpossible|go\.sum"
                         r"|was not found in https?://|peer dep"),
    ("LINT_ERROR", r"eslint|ruff|flake8|pylint|mypy|prettier|golangci|stylelint|max-warnings|\b[efw]\d{3}\b"
                   r"|no-unused-vars|line too long"),
    ("BUILD_ERROR", r"compilation (error|failure)|cannot find symbol|error ts\d+|error\[e\d+\]|\bundefined: "
                    r"|unresolved reference|could not compile|syntax ?error"),
    ("TEST_FAILURE", r"assert|tests? failed|--- fail|<<< failure|test failures|^failed \S+::"
                     r"|expected.*(received|but was|got)|\bfail\b"),
    ("DOCKER_ERROR", r"dockerfile|failed to solve|copy failed|buildx|pull access denied|manifest unknown"),
    ("CONFIG_ERROR", r"input required|not supplied|yaml|invalid config|credential|environment variable"
                     r"|permission_denied"),
    ("DEPLOY_ERROR", r"rollout|progress deadline|crashloopbackoff|upgrade failed|servicesstable"
                     r"|failed to deploy|deployment failed"),
]
_COMPILED = [(cat, re.compile(rx, re.IGNORECASE)) for cat, rx in RULES]


def classify_line(line: str) -> Optional[str]:
    for category, rx in _COMPILED:
        if rx.search(line):
            return category
    return None


def analyse(cleaned: str) -> dict:
    """Same shape as FailureAnalysis, from rules alone."""
    primary = primary_error_line(cleaned)
    category = classify_line(primary) if primary else None
    if category is None:
        category = next((c for c in map(classify_line, cleaned.splitlines()) if c), "UNKNOWN")
    evidence = keyword_evidence(cleaned)
    return {
        "category": category,
        "root_cause": primary or "",
        "suggested_fix": "",
        "confidence": 0.5 if category != "UNKNOWN" else 0.0,
        "evidence_lines": [e["line"] for e in evidence],
    }

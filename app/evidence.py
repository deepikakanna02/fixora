"""
evidence.py
-----------
Which log lines a diagnosis rests on, and a stable fingerprint of the
failure so repeats of the same cause can be grouped.

- `number_lines` prefixes each line of the cleaned log with its number. The
  model is asked to cite the numbers of the lines it used.
- `ground_evidence` keeps only cited numbers that exist in the log and
  attaches the real text, so the UI never shows a line the model made up.
- `keyword_evidence` is the deterministic fallback when the model cites
  nothing usable (or no model ran at all).
- `failure_signature` picks the most specific error line and normalises the
  parts that change from run to run (numbers, paths, hashes, URLs), so the
  same root cause in build 41 and build 97 hashes to the same value.
"""
from __future__ import annotations

import hashlib
import re
from typing import Iterable

MAX_EVIDENCE_LINES = 8
MAX_LINE_CHARS = 400

_ERROR_MARKERS = re.compile(
    r"error|fatal|exception|failed|failure|cannot|could not|no such file|refused|"
    r"timed? ?out|killed|oom|denied|not found|panic|traceback|assert|"
    # test runners and compilers that do not say "error"
    r"\bfail\b|^\s*(expected|received|want|got):|, want |\bundefined: |unresolved reference|"
    r"mismatched types|incompatible types|\u25cf ",
    re.IGNORECASE,
)
# Summary lines that say *that* something failed, not *why*.
_GENERIC = re.compile(
    r"^\W*(\[?error\]?:?\s*)?(build failure|(build|job|pipeline|step) failed)\W*$"
    r"|^\W*\[info\] build failure"
    r"|process (completed|exited) with (exit )?code"
    r"|^##\[error\]process completed"
    r"|npm err! a complete log of this run"
    r"|npm err! test failed\.\s+see above"
    r"|^\W*error: script .* failed"
    r"|for more information about the errors"
    r"|re-run maven using the -x switch"
    r"|^\[error\]\s*$"
    r"|^\[error\] -> \[help 1\]"
    r"|^\W*failed\W*$"
    r"|^\W*fail\W*$"
    r"|^\W*(fail|ok)\s+\S+\s+[\d.]+s\W*$"
    r"|^\W*tests?:\s+\d+ failed"
    r"|^\W*test suites?:\s+\d+ failed"
    r"|^\W*(\[info\]\s*)?\d+ (errors?|problems?)\b",
    re.IGNORECASE,
)
# Strong signals: these lines usually *are* the cause.
_STRONG = re.compile(
    r"error:|error\[|exception:|fatal:|fatal error|assertionerror|cannot find|"
    r"could not (find|resolve)|no matching distribution|heap out of memory|"
    r"oomkilled|exit code 137|connection (refused|timed out)|timed out|"
    r"copy failed|not found|permission denied|npm err! (code|404|eresolve)|"
    r"--- fail:|^\W*fail\s+\S+\.(test|spec)\.|, want |undefined: |unresolved reference|"
    r"mismatched types|incompatible types|^\s*expected:",
    re.IGNORECASE,
)


def number_lines(text: str) -> str:
    """'line one\\nline two' -> '   1 | line one\\n   2 | line two'."""
    lines = text.split("\n")
    width = max(4, len(str(len(lines))))
    return "\n".join(f"{i:>{width}} | {line}" for i, line in enumerate(lines, start=1))


def _line(lines: list[str], n: int) -> dict:
    return {"line": n, "text": lines[n - 1][:MAX_LINE_CHARS]}


def ground_evidence(text: str, cited: Iterable[int], limit: int = MAX_EVIDENCE_LINES) -> list[dict]:
    """Keep cited 1-based line numbers that exist and are not blank, in log order."""
    lines = text.split("\n")
    seen: set[int] = set()
    for raw in cited or []:
        try:
            n = int(raw)
        except (TypeError, ValueError):
            continue
        if 1 <= n <= len(lines) and lines[n - 1].strip():
            seen.add(n)
    return [_line(lines, n) for n in sorted(seen)[:limit]]


def keyword_evidence(text: str, limit: int = 6) -> list[dict]:
    """Error-looking lines, strongest first in score but returned in log order."""
    lines = text.split("\n")
    scored = []
    for i, line in enumerate(lines, start=1):
        if not line.strip() or not _ERROR_MARKERS.search(line):
            continue
        score = 2 if _STRONG.search(line) else 1
        if _GENERIC.search(line.strip()):
            score = 0
        scored.append((score, i))
    # Summary lines only when there is nothing more specific.
    if any(s for s, _ in scored):
        scored = [(s, i) for s, i in scored if s]
    best = sorted(scored, key=lambda s: (-s[0], s[1]))[:limit]
    return [_line(lines, n) for _, n in sorted(best, key=lambda s: s[1])]


def primary_error_line(text: str) -> str | None:
    """The first specific error line; falls back to the first error-ish line."""
    lines = [ln.strip() for ln in text.split("\n") if ln.strip()]
    for pattern in (_STRONG, _ERROR_MARKERS):
        for line in lines:
            if pattern.search(line) and not _GENERIC.search(line):
                return line
    return None


_URL = re.compile(r"https?://\S+")
_WIN_PATH = re.compile(r"[a-z]:\\[^\s:'\"]+", re.IGNORECASE)
_PATH = re.compile(r"(?<![\w.])(?:\.{0,2}/)?(?:[\w@.+-]+/){2,}[\w@.+-]*")
_HEX = re.compile(r"\b(?=[0-9a-f]*\d)(?=[0-9a-f]*[a-f])[0-9a-f]{7,}\b")
_NUM = re.compile(r"\d+")
# [ERROR], ##[error], "app: [WARN]", and pytest's "E   " failure prefix.
_LOG_PREFIX = re.compile(r"^(\[\w+\]|##\[\w+\]|\w+:\s+\[\w+\]|E\s{2,})\s*")
_SPACE = re.compile(r"\s+")


def normalise(line: str) -> str:
    s = _LOG_PREFIX.sub("", line.strip())
    s = _URL.sub("<url>", s)
    s = _WIN_PATH.sub("<path>", s)
    s = _PATH.sub(lambda m: "<path>/" + m.group(0).rstrip("/").rsplit("/", 1)[-1], s)
    s = _HEX.sub("<hex>", s.lower())
    s = _NUM.sub("<n>", s)
    return _SPACE.sub(" ", s).strip()[:300]


def failure_signature(text: str) -> tuple[str | None, str | None]:
    """(16-char hash, normalised text) of the primary error line, or (None, None)."""
    line = primary_error_line(text)
    if not line:
        return None, None
    norm = normalise(line)
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:16], norm

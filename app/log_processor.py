"""
log_processor.py
----------------
Turns a raw CI console log into a compact snippet for the LLM:
strip ANSI codes, timestamps and Jenkins noise, keep the error regions,
and cap the size. All methods are static (the processor holds no state),
so both `LogProcessor.process(log)` and `LogProcessor().process(log)` work.
"""
import re

CHARS_PER_TOKEN = 4  # rough estimate used for budgeting
TRUNCATION_MARKER = "\n...[TRUNCATED]...\n"


class LogProcessor:
    TIMESTAMP_PATTERNS = [
        # ISO 8601, with or without fractional seconds (GitHub Actions, Docker)
        re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z\s*", re.MULTILINE),
        re.compile(r"^\[\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\]\s*", re.MULTILINE),  # Jenkins
        re.compile(r"^\d{10}\s+", re.MULTILINE),  # Unix epoch
    ]
    ANSI_ESCAPE = re.compile(r"\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])")
    CONSOLE_NOISE = [
        re.compile(r"^Started by.*$", re.MULTILINE),
        re.compile(r"^Building in workspace.*$", re.MULTILINE),
        re.compile(r"^\[Pipeline\].*$", re.MULTILINE),
    ]
    KEYWORDS = [
        "error", "fatal", "exception", "failed", "failure", "oomkilled",
        "cannot", "no such file", "connection refused", "timeout", "timed out",
        "exit code", "killed",
    ]

    @staticmethod
    def clean(raw_log: str) -> str:
        text = LogProcessor.ANSI_ESCAPE.sub("", raw_log or "")
        for pattern in LogProcessor.TIMESTAMP_PATTERNS:
            text = pattern.sub("", text)
        for pattern in LogProcessor.CONSOLE_NOISE:
            text = pattern.sub("", text)
        text = re.sub(r"\n{3,}", "\n\n", text)
        return text.strip()

    @staticmethod
    def extract_key_lines(log: str, context_lines: int = 2) -> str:
        """
        Return every line that matches a failure keyword plus `context_lines`
        of context on each side. Overlapping windows are merged and separate
        regions are joined with '---', so a line that repeats in two places
        is kept in both (the old set-based dedup dropped the second one).
        """
        lines = log.split("\n")
        keep = set()
        for i, line in enumerate(lines):
            lower = line.lower()
            if any(k in lower for k in LogProcessor.KEYWORDS):
                keep.update(range(max(0, i - context_lines), min(len(lines), i + context_lines + 1)))

        out, prev = [], None
        for i in sorted(keep):
            if prev is not None and i != prev + 1:
                out.append("---")
            out.append(lines[i])
            prev = i
        return "\n".join(out)

    @staticmethod
    def truncate(text: str, max_chars: int) -> str:
        """Cap text at max_chars, keeping 20% head and 80% tail (the tail is
        where build tools print the final error). Never exceeds max_chars."""
        if len(text) <= max_chars:
            return text
        budget = max_chars - len(TRUNCATION_MARKER)
        if budget <= 0:
            return text[-max_chars:]
        head = int(budget * 0.2)
        tail = budget - head
        return text[:head] + TRUNCATION_MARKER + (text[-tail:] if tail else "")

    @staticmethod
    def process(raw_log: str, max_tokens: int = 4000) -> str:
        max_chars = max_tokens * CHARS_PER_TOKEN
        cleaned = LogProcessor.clean(raw_log)
        if len(cleaned) <= max_chars:
            # Whole log fits: send it all, context beats keyword guessing.
            return cleaned
        key_lines = LogProcessor.extract_key_lines(cleaned)
        # Long log: send the error regions (or the cleaned log if no keyword matched).
        return LogProcessor.truncate(key_lines or cleaned, max_chars)

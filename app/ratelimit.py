"""
ratelimit.py
------------
Token-bucket rate limiting per client and per kind of request.

Submitting a log costs model money, so it gets a tight bucket; reads get a
loose one; health checks and CORS preflights are never limited. Buckets live
in process memory, which is right for a single instance; several instances
behind a load balancer would each allow the full rate (a shared store such as
Redis would fix that).
"""
import os
import time
from dataclasses import dataclass, field
from typing import Optional


@dataclass(frozen=True)
class Rule:
    name: str
    per_minute: int
    methods: frozenset = frozenset()
    prefixes: tuple = ()

    def matches(self, method: str, path: str) -> bool:
        return (not self.methods or method in self.methods) and (
            not self.prefixes or path.startswith(self.prefixes))


def default_rules() -> list[Rule]:
    analyze = int(os.getenv("RATE_LIMIT_ANALYZE_PER_MINUTE", "20"))
    general = int(os.getenv("RATE_LIMIT_PER_MINUTE", "300"))
    return [
        Rule("analyze", analyze, frozenset({"POST"}), ("/analyze-failure", "/github/repos")),
        Rule("webhook", max(general, 120), frozenset({"POST"}), ("/webhooks/",)),
        Rule("general", general),
    ]


EXEMPT_PREFIXES = ("/health", "/docs", "/redoc", "/openapi.json")


@dataclass
class _Bucket:
    tokens: float
    updated: float


@dataclass
class Decision:
    allowed: bool
    rule: Rule
    remaining: int
    retry_after: float = 0.0


@dataclass
class RateLimiter:
    rules: list[Rule] = field(default_factory=default_rules)
    enabled: bool = field(default_factory=lambda: os.getenv("RATE_LIMIT_ENABLED", "true").lower() == "true")
    clock: callable = time.monotonic
    _buckets: dict = field(default_factory=dict)
    _checks: int = 0

    def reset(self) -> None:
        self._buckets.clear()

    def rule_for(self, method: str, path: str) -> Optional[Rule]:
        if method == "OPTIONS" or path.startswith(EXEMPT_PREFIXES):
            return None
        return next((r for r in self.rules if r.matches(method, path)), None)

    def check(self, client: str, method: str, path: str) -> Optional[Decision]:
        """None when the request is not limited at all."""
        rule = self.rule_for(method, path) if self.enabled else None
        if rule is None:
            return None
        now = self.clock()
        capacity = float(rule.per_minute)
        rate = capacity / 60.0  # tokens per second
        key = (client, rule.name)
        bucket = self._buckets.get(key)
        if bucket is None:
            bucket = self._buckets[key] = _Bucket(tokens=capacity, updated=now)
        else:
            bucket.tokens = min(capacity, bucket.tokens + (now - bucket.updated) * rate)
            bucket.updated = now
        self._gc(now)
        if bucket.tokens >= 1:
            bucket.tokens -= 1
            return Decision(True, rule, int(bucket.tokens))
        return Decision(False, rule, 0, retry_after=(1 - bucket.tokens) / rate)

    def _gc(self, now: float) -> None:
        # Every 1000 checks, forget buckets idle long enough to be full again.
        self._checks += 1
        if self._checks % 1000:
            return
        stale = [k for k, b in self._buckets.items() if now - b.updated > 120]
        for key in stale:
            del self._buckets[key]

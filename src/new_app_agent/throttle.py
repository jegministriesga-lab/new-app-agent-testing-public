"""Sliding-window input-token throttle for Anthropic API calls.

Wraps anthropic.Anthropic so multi-scenario runs stay under the org's
input-tokens-per-minute cap without relying on the SDK's reactive 429
backoff (which still consumes wall time and fails the tier-1 budget
fast). The throttle proactively sleeps before each call when the
estimated token cost would push the rolling 60-second window over the
cap, then records the actual usage post-response so future estimates
are calibrated.

Usage:
    raw = anthropic.Anthropic(api_key=...)
    client = ThrottledAnthropic(raw, tokens_per_minute=30000)
    # Use `client` everywhere `raw` would be used. .messages.create is
    # throttled; .messages.stream passes through (one-shot calls).
"""

from __future__ import annotations

import os
import threading
import time
from typing import Any


def default_rate_cap() -> int:
    """Per-minute input-token cap. Tier 1 default; override via env."""
    try:
        return int(os.environ.get("ANTHROPIC_INPUT_TOKENS_PER_MINUTE", "30000"))
    except ValueError:
        return 30000


class TokenBudget:
    """Sliding-window input-token tracker. Thread-safe."""

    def __init__(self, *, tokens_per_minute: int, window_seconds: float = 60.0) -> None:
        self._cap = max(1, int(tokens_per_minute))
        self._window = float(window_seconds)
        # List of (recorded_at_monotonic, tokens) pairs.
        self._usage: list[tuple[float, int]] = []
        self._lock = threading.Lock()

    def record(self, input_tokens: int) -> None:
        """Record observed input-token usage from a completed call."""
        if input_tokens <= 0:
            return
        with self._lock:
            self._usage.append((time.monotonic(), int(input_tokens)))
            self._prune_locked()

    def wait_for_budget(self, *, estimated_tokens: int) -> float:
        """Block until estimated_tokens would fit in the window. Returns slept seconds."""
        if estimated_tokens <= 0:
            estimated_tokens = 1
        # Cap the estimate so an over-large estimate can never block forever.
        if estimated_tokens > self._cap:
            estimated_tokens = self._cap
        sleep_seconds = self._compute_sleep(estimated_tokens)
        if sleep_seconds > 0:
            time.sleep(sleep_seconds)
        return sleep_seconds

    def _compute_sleep(self, estimated_tokens: int) -> float:
        with self._lock:
            self._prune_locked()
            current = sum(t for _, t in self._usage)
            if current + estimated_tokens <= self._cap:
                return 0.0
            # Need to wait until enough oldest entries fall out of the window
            # to make room. Each entry expires at recorded_at + window.
            now = time.monotonic()
            needed = (current + estimated_tokens) - self._cap
            freed = 0
            wait_until = now
            # Sorted in insertion order, which is also chronological.
            for ts, tokens in self._usage:
                freed += tokens
                # +0.05s slack so we don't wake exactly at the boundary
                # and race the server's own window calculation.
                wait_until = max(wait_until, ts + self._window + 0.05)
                if freed >= needed:
                    break
            return max(0.0, wait_until - now)

    def _prune_locked(self) -> None:
        cutoff = time.monotonic() - self._window
        self._usage = [(t, n) for t, n in self._usage if t > cutoff]


class _ThrottledMessages:
    """Wraps client.messages — throttles .create, passes through .stream."""

    def __init__(self, real: Any, budget: TokenBudget) -> None:
        self._real = real
        self._budget = budget
        # Bootstrap estimate before we've seen any calls. Roughly:
        # system (~500) + tools (~2000) + brief (~2000) + scenario (~300).
        self._last_usage = 5000

    def create(self, **kw: Any) -> Any:
        # 1.15x safety factor on last observed usage to account for
        # growth in conversation history each iteration.
        estimate = max(1000, int(self._last_usage * 1.15))
        slept = self._budget.wait_for_budget(estimated_tokens=estimate)
        if slept > 0.5:
            # Surface as a debuggable signal but don't spam at sub-half-second sleeps.
            import logging
            logging.getLogger(__name__).info(
                "throttle: slept %.1fs before messages.create (est %d tokens)",
                slept, estimate,
            )
        resp = self._real.create(**kw)
        usage = getattr(resp, "usage", None)
        actual = getattr(usage, "input_tokens", None)
        if actual:
            self._last_usage = int(actual)
            self._budget.record(self._last_usage)
        return resp

    def stream(self, **kw: Any) -> Any:
        # Streaming is one-shot per phase (planner, occasionally reporter
        # for very long summaries). Pass through unmodified — the SDK's
        # own retry handles 429s on these without breaking budget logic.
        return self._real.stream(**kw)

    def __getattr__(self, name: str) -> Any:
        # Forward anything we haven't wrapped (count, batches, etc.).
        return getattr(self._real, name)


class ThrottledAnthropic:
    """Drop-in wrapper around anthropic.Anthropic with sliding-window throttle."""

    def __init__(self, client: Any, *, tokens_per_minute: int) -> None:
        self._client = client
        self.budget = TokenBudget(tokens_per_minute=tokens_per_minute)
        self.messages = _ThrottledMessages(client.messages, self.budget)

    def __getattr__(self, name: str) -> Any:
        # Forward everything else (e.g. .with_options, .api_key, .beta).
        return getattr(self._client, name)

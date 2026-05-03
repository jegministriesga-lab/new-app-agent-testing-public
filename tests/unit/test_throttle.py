"""Tests for the sliding-window input-token throttle."""

import time
from unittest.mock import MagicMock

from new_app_agent.throttle import ThrottledAnthropic, TokenBudget


def test_budget_within_cap_does_not_block():
    b = TokenBudget(tokens_per_minute=10000, window_seconds=60)
    b.record(5000)
    slept = b.wait_for_budget(estimated_tokens=4000)
    assert slept == 0.0


def test_budget_blocks_when_over_cap():
    # Use a tiny window so the test runs fast.
    b = TokenBudget(tokens_per_minute=10000, window_seconds=0.5)
    b.record(8000)
    t0 = time.monotonic()
    slept = b.wait_for_budget(estimated_tokens=5000)
    elapsed = time.monotonic() - t0
    assert slept > 0
    assert elapsed >= 0.4  # actually waited (allowing scheduler slack)
    # After the wait, the window has rolled — next request should pass.
    slept2 = b.wait_for_budget(estimated_tokens=5000)
    assert slept2 == 0.0


def test_budget_prunes_expired_entries():
    b = TokenBudget(tokens_per_minute=10000, window_seconds=0.2)
    b.record(9000)
    time.sleep(0.3)
    # Old entry should be pruned; full cap is available.
    slept = b.wait_for_budget(estimated_tokens=8000)
    assert slept == 0.0


def test_throttled_client_records_actual_usage_and_passes_through_response():
    fake = MagicMock()
    resp = MagicMock()
    resp.usage = MagicMock(input_tokens=12345)
    fake.messages.create.return_value = resp

    throttled = ThrottledAnthropic(fake, tokens_per_minute=100000)
    out = throttled.messages.create(model="x", max_tokens=10, messages=[])
    assert out is resp
    fake.messages.create.assert_called_once()
    # Subsequent estimate should now reflect the observed usage,
    # not the bootstrap default.
    assert throttled.messages._last_usage == 12345


def test_throttled_client_handles_missing_usage_field_gracefully():
    fake = MagicMock()
    resp = MagicMock(spec=[])  # no .usage attribute at all
    fake.messages.create.return_value = resp
    throttled = ThrottledAnthropic(fake, tokens_per_minute=100000)
    # Should not raise; estimate stays at bootstrap.
    boot = throttled.messages._last_usage
    out = throttled.messages.create(model="x", max_tokens=10, messages=[])
    assert out is resp
    assert throttled.messages._last_usage == boot


def test_throttled_client_passes_through_stream():
    fake = MagicMock()
    sentinel = MagicMock()
    fake.messages.stream.return_value = sentinel
    throttled = ThrottledAnthropic(fake, tokens_per_minute=100000)
    out = throttled.messages.stream(model="x", max_tokens=10, messages=[])
    assert out is sentinel
    fake.messages.stream.assert_called_once()

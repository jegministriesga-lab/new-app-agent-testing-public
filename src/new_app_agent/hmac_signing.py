"""HMAC signing for the test-mode header contract.

Both sides of the contract live here so unit tests can round-trip and the
verifier can be ported into target apps.
"""

from __future__ import annotations

import hashlib
import hmac
import time

DEFAULT_MAX_AGE_SECONDS = 60

# Header names — keep in lockstep with the design spec.
H_TEST_MODE = "X-Test-Mode"
H_USER_ID = "X-Test-User-Id"
H_RUN_ID = "X-Test-Run-Id"
H_TIMESTAMP = "X-Test-Mode-Timestamp"
H_SIGNATURE = "X-Test-Mode-Signature"


def _payload(test_mode: str, user_id: str, run_id: str, timestamp: str) -> bytes:
    return f"{test_mode}|{user_id}|{run_id}|{timestamp}".encode("utf-8")


def sign(*, secret: str, test_mode: str, user_id: str, run_id: str, timestamp: str) -> str:
    return hmac.new(
        secret.encode("utf-8"),
        _payload(test_mode, user_id, run_id, timestamp),
        hashlib.sha256,
    ).hexdigest()


def verify(
    *,
    secret: str,
    test_mode: str,
    user_id: str,
    run_id: str,
    timestamp: str,
    signature: str,
    max_age_seconds: int = DEFAULT_MAX_AGE_SECONDS,
) -> bool:
    try:
        ts_int = int(timestamp)
    except ValueError:
        return False
    if abs(int(time.time()) - ts_int) > max_age_seconds:
        return False
    expected = sign(
        secret=secret,
        test_mode=test_mode,
        user_id=user_id,
        run_id=run_id,
        timestamp=timestamp,
    )
    return hmac.compare_digest(expected, signature)


def build_test_mode_headers(*, secret: str, user_id: str, run_id: str) -> dict[str, str]:
    timestamp = str(int(time.time()))
    sig = sign(
        secret=secret,
        test_mode="1",
        user_id=user_id,
        run_id=run_id,
        timestamp=timestamp,
    )
    return {
        H_TEST_MODE: "1",
        H_USER_ID: user_id,
        H_RUN_ID: run_id,
        H_TIMESTAMP: timestamp,
        H_SIGNATURE: sig,
    }

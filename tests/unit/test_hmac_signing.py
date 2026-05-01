import time

import pytest

from new_app_agent.hmac_signing import (
    DEFAULT_MAX_AGE_SECONDS,
    build_test_mode_headers,
    sign,
    verify,
)


def test_sign_is_deterministic():
    sig1 = sign(secret="s3cret", test_mode="1", user_id="123", run_id="abc", timestamp="1700000000")
    sig2 = sign(secret="s3cret", test_mode="1", user_id="123", run_id="abc", timestamp="1700000000")
    assert sig1 == sig2
    assert len(sig1) == 64  # SHA-256 hex


def test_sign_changes_with_secret():
    a = sign(secret="a", test_mode="1", user_id="123", run_id="abc", timestamp="1700000000")
    b = sign(secret="b", test_mode="1", user_id="123", run_id="abc", timestamp="1700000000")
    assert a != b


def test_verify_round_trip():
    secret = "shared-secret"
    ts = str(int(time.time()))
    sig = sign(secret=secret, test_mode="1", user_id="42", run_id="r1", timestamp=ts)
    assert verify(
        secret=secret,
        test_mode="1",
        user_id="42",
        run_id="r1",
        timestamp=ts,
        signature=sig,
    )


def test_verify_rejects_tampered_user():
    secret = "shared-secret"
    ts = str(int(time.time()))
    sig = sign(secret=secret, test_mode="1", user_id="42", run_id="r1", timestamp=ts)
    assert not verify(
        secret=secret,
        test_mode="1",
        user_id="999",  # tampered
        run_id="r1",
        timestamp=ts,
        signature=sig,
    )


def test_verify_rejects_old_timestamp():
    secret = "shared-secret"
    old_ts = str(int(time.time()) - DEFAULT_MAX_AGE_SECONDS - 10)
    sig = sign(secret=secret, test_mode="1", user_id="42", run_id="r1", timestamp=old_ts)
    assert not verify(
        secret=secret,
        test_mode="1",
        user_id="42",
        run_id="r1",
        timestamp=old_ts,
        signature=sig,
    )


def test_build_headers_returns_full_set():
    headers = build_test_mode_headers(secret="s", user_id="123", run_id="r1")
    assert headers["X-Test-Mode"] == "1"
    assert headers["X-Test-User-Id"] == "123"
    assert headers["X-Test-Run-Id"] == "r1"
    assert headers["X-Test-Mode-Timestamp"].isdigit()
    assert len(headers["X-Test-Mode-Signature"]) == 64

import json
from uuid import UUID

import httpx
import pytest

from new_app_agent.hmac_signing import (
    H_RUN_ID,
    H_SIGNATURE,
    H_TEST_MODE,
    H_TIMESTAMP,
    H_USER_ID,
)
from new_app_agent.test_mode_client import TestModeClient


def _capturing_transport(captured: list):
    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        if request.url.path.endswith("/cleanup"):
            return httpx.Response(200, json={"deleted": {"records": 3}})
        if request.url.path.endswith("/status"):
            return httpx.Response(200, json={"live_test_records": 0})
        return httpx.Response(200, json={"ok": True})
    return httpx.MockTransport(handler)


def test_client_attaches_test_mode_headers():
    captured: list[httpx.Request] = []
    client = TestModeClient(
        base_url="http://app.local",
        secret="shh",
        run_id=UUID("00000000-0000-0000-0000-000000000001"),
        transport=_capturing_transport(captured),
    )
    client.get("/some/path", user_id="123")
    assert len(captured) == 1
    h = captured[0].headers
    assert h[H_TEST_MODE] == "1"
    assert h[H_USER_ID] == "123"
    assert h[H_RUN_ID] == "00000000-0000-0000-0000-000000000001"
    assert h[H_TIMESTAMP].isdigit()
    assert len(h[H_SIGNATURE]) == 64


def test_client_cleanup_returns_summary():
    captured: list[httpx.Request] = []
    client = TestModeClient(
        base_url="http://app.local",
        secret="shh",
        run_id=UUID("00000000-0000-0000-0000-000000000002"),
        transport=_capturing_transport(captured),
    )
    summary = client.cleanup()
    assert summary == {"records": 3}
    assert captured[0].method == "POST"
    assert captured[0].url.path == "/admin/test/cleanup"


def test_client_status_returns_count():
    captured: list[httpx.Request] = []
    client = TestModeClient(
        base_url="http://app.local",
        secret="shh",
        run_id=UUID("00000000-0000-0000-0000-000000000003"),
        transport=_capturing_transport(captured),
    )
    count = client.status_live_test_records()
    assert count == 0
    assert captured[0].url.path == "/admin/test/status"

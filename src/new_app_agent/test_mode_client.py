"""HTTP client that automatically attaches test-mode headers."""

from __future__ import annotations

from typing import Any, Optional
from uuid import UUID

import httpx

from .hmac_signing import build_test_mode_headers


class TestModeClient:
    """Wraps httpx.Client; injects test-mode headers per request."""

    def __init__(
        self,
        *,
        base_url: str,
        secret: str,
        run_id: UUID,
        path_prefix: str = "",
        transport: Optional[httpx.BaseTransport] = None,
        timeout: float = 15.0,
    ) -> None:
        self._secret = secret
        self._run_id = str(run_id)
        # Strip a single trailing slash so concatenation doesn't double up.
        self._prefix = path_prefix.rstrip("/")
        self._client = httpx.Client(
            base_url=base_url,
            transport=transport,
            timeout=timeout,
            follow_redirects=False,
        )

    def _headers(self, *, user_id: str, extra: Optional[dict[str, str]] = None) -> dict[str, str]:
        h = build_test_mode_headers(
            secret=self._secret, user_id=user_id, run_id=self._run_id
        )
        if extra:
            h.update(extra)
        return h

    def get(self, path: str, *, user_id: str = "", **kw: Any) -> httpx.Response:
        kw.setdefault("headers", {}).update(self._headers(user_id=user_id))
        return self._client.get(path, **kw)

    def post(self, path: str, *, user_id: str = "", **kw: Any) -> httpx.Response:
        kw.setdefault("headers", {}).update(self._headers(user_id=user_id))
        return self._client.post(path, **kw)

    def cleanup(self, *, user_id: str = "") -> dict[str, int]:
        resp = self.post(f"{self._prefix}/admin/test/cleanup", user_id=user_id)
        resp.raise_for_status()
        return resp.json().get("deleted", {})

    def status_live_test_records(self, *, user_id: str = "") -> int:
        resp = self.get(f"{self._prefix}/admin/test/status", user_id=user_id)
        resp.raise_for_status()
        return int(resp.json()["live_test_records"])

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "TestModeClient":
        return self

    def __exit__(self, *_: Any) -> None:
        self.close()

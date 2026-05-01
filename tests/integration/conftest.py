import os
import threading
import time
from contextlib import contextmanager

import httpx
import pytest
import uvicorn


@pytest.fixture
def fixture_app_url():
    os.environ.setdefault("TEST_MODE_HMAC_SECRET", "test-secret")
    from tests.fixtures.fixture_app.main import app  # late import: env var first
    config = uvicorn.Config(app, host="127.0.0.1", port=8771, log_level="warning")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(100):
        try:
            httpx.get("http://127.0.0.1:8771/")
            break
        except Exception:
            time.sleep(0.05)
    try:
        yield "http://127.0.0.1:8771"
    finally:
        server.should_exit = True
        thread.join(timeout=3)

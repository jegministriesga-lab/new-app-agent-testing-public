import os
import threading
import time
from contextlib import contextmanager
from uuid import uuid4

import httpx
import pytest
import uvicorn

os.environ.setdefault("TEST_MODE_HMAC_SECRET", "test-secret")

from new_app_agent.pco_auth import (  # noqa: E402
    PersonaCredential,
    PersonaSession,
    fixture_login,
)
from tests.fixtures.fixture_app.main import app  # noqa: E402


@contextmanager
def _running_app(port: int):
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    # Wait for server up.
    for _ in range(50):
        try:
            httpx.get(f"http://127.0.0.1:{port}/")
            break
        except Exception:
            time.sleep(0.1)
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        thread.join(timeout=3)


def test_fixture_login_returns_storage_state():
    with _running_app(8765) as base:
        cred = PersonaCredential(persona_id="applicant", login_as="u_applicant")
        session = fixture_login(base_url=base, credential=cred)
        assert isinstance(session, PersonaSession)
        assert session.persona_id == "applicant"
        # storage_state JSON contains cookies as objects: {"name": "fixture_session", "value": "u_applicant", ...}
        assert '"fixture_session"' in session.storage_state_json
        assert '"u_applicant"' in session.storage_state_json

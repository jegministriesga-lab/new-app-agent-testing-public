from pathlib import Path

import keyring
import pytest
from fastapi.testclient import TestClient

from new_app_agent.ui.server import create_app


@pytest.fixture
def in_memory_keyring(monkeypatch):
    store: dict = {}
    class _Mem(keyring.backend.KeyringBackend):
        priority = 1
        def get_password(self, s, u): return store.get((s, u))
        def set_password(self, s, u, p): store[(s, u)] = p
        def delete_password(self, s, u): store.pop((s, u), None)
    keyring.set_keyring(_Mem())
    return store


@pytest.fixture
def client(tmp_path: Path, in_memory_keyring):
    return TestClient(create_app(base_dir=tmp_path))


def test_settings_starts_empty(client):
    r = client.get("/api/settings")
    assert r.status_code == 200
    body = r.json()
    assert body["anthropic_api_key_set"] is False
    assert body["models"]["planner"].startswith("claude-")


def test_set_then_get(client):
    client.put("/api/settings/anthropic-key", json={"value": "sk-ant-x"})
    body = client.get("/api/settings").json()
    assert body["anthropic_api_key_set"] is True


def test_clear(client):
    client.put("/api/settings/anthropic-key", json={"value": "sk-ant-x"})
    client.delete("/api/settings/anthropic-key")
    assert client.get("/api/settings").json()["anthropic_api_key_set"] is False


def test_empty_key_400(client):
    r = client.put("/api/settings/anthropic-key", json={"value": "  "})
    assert r.status_code == 400

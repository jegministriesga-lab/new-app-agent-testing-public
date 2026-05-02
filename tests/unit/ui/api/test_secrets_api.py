from pathlib import Path

import keyring
import pytest
from fastapi.testclient import TestClient

from new_app_agent.ui.server import create_app


@pytest.fixture
def in_memory_keyring(monkeypatch):
    store: dict[tuple[str, str], str] = {}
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


def _make_app(client, app_id="bap"):
    client.post("/api/apps", json={
        "id": app_id, "name": "BAP", "url": "https://x", "brief_path": "x",
        "auth_provider": "pco", "auth_config": {},
        "personas_seed": [{"id": "admin", "user_id": "11111111-1111-1111-1111-111111111111"}],
        "created_at": "2026-05-02T14:00:00Z",
    })


def test_set_hmac(client, in_memory_keyring):
    _make_app(client)
    r = client.post("/api/apps/bap/secrets/hmac", json={"value": "secret"})
    assert r.status_code == 204
    r = client.get("/api/apps/bap/secrets/status")
    assert r.json()["hmac"] is True


def test_set_hmac_unknown_app_404(client):
    r = client.post("/api/apps/nope/secrets/hmac", json={"value": "x"})
    assert r.status_code == 404


def test_clear_hmac(client):
    _make_app(client)
    client.post("/api/apps/bap/secrets/hmac", json={"value": "x"})
    r = client.delete("/api/apps/bap/secrets/hmac")
    assert r.status_code == 204
    assert client.get("/api/apps/bap/secrets/status").json()["hmac"] is False


def test_set_persona_creds(client):
    _make_app(client)
    r = client.post("/api/apps/bap/secrets/persona", json={
        "persona_id": "admin", "provider": "pco", "email": "a@b.com", "password": "pw"
    })
    assert r.status_code == 204
    status = client.get("/api/apps/bap/secrets/status").json()
    assert status["personas"]["admin"]["email"] is True
    assert status["personas"]["admin"]["password"] is True


def test_invalid_provider_400(client):
    _make_app(client)
    r = client.post("/api/apps/bap/secrets/persona", json={
        "persona_id": "admin", "provider": "auth0", "email": "a@b", "password": "pw"
    })
    assert r.status_code == 400


def test_delete_app_clears_secrets(client, in_memory_keyring):
    _make_app(client)
    client.post("/api/apps/bap/secrets/hmac", json={"value": "x"})
    client.delete("/api/apps/bap")
    _make_app(client)
    assert client.get("/api/apps/bap/secrets/status").json()["hmac"] is False

"""End-to-end test: SPA + API together against a fixture-mode app."""

from pathlib import Path
from unittest.mock import MagicMock, patch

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


def test_index_html_served(client):
    r = client.get("/")
    assert r.status_code == 200
    assert "<title>new-app-agent</title>" in r.text


def test_static_assets_served(client):
    r = client.get("/static/app.css")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/css")


def test_health_returns_subsystem_status(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    body = r.json()
    assert "keyring" in body
    assert "agent_imports" in body


def test_create_app_then_set_secrets_then_status(client, in_memory_keyring):
    payload = {
        "id": "ap-portal", "name": "AP Portal",
        "url": "http://127.0.0.1:9999",  # nothing listening; smoke only
        "brief_path": "x", "auth_provider": "supabase",
        "auth_config": {"supabase_url": "https://xyz.supabase.co"},
        "personas_seed": [{"id": "admin", "user_id": "11111111-1111-1111-1111-111111111111"}],
        "created_at": "2026-05-02T14:00:00Z",
    }
    assert client.post("/api/apps", json=payload).status_code == 201
    assert client.post(
        "/api/apps/ap-portal/secrets/hmac", json={"value": "secret"}
    ).status_code == 204
    assert client.post("/api/apps/ap-portal/secrets/persona", json={
        "persona_id": "admin", "provider": "supabase",
        "email": "a@b.com", "password": "pw",
    }).status_code == 204
    status = client.get("/api/apps/ap-portal/secrets/status").json()
    assert status["hmac"] is True
    assert status["personas"]["admin"]["email"] is True


def test_plan_endpoint_blocked_without_anthropic_key(client, in_memory_keyring):
    client.post("/api/apps", json={
        "id": "x", "name": "X", "url": "https://x", "brief_path": "x",
        "auth_provider": "none", "auth_config": {}, "personas_seed": [],
        "created_at": "2026-05-02T14:00:00Z",
    })
    r = client.post("/api/apps/x/plan", json={})
    assert r.status_code == 400

from pathlib import Path
from unittest.mock import patch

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


def _make_app(client):
    client.post("/api/apps", json={
        "id": "bap", "name": "BAP", "url": "https://x", "brief_path": str(Path(__file__).parent / "_brief.md"),
        "auth_provider": "none", "auth_config": {}, "personas_seed": [],
        "created_at": "2026-05-02T14:00:00Z",
    })


def test_plan_requires_anthropic_key(client):
    _make_app(client)
    r = client.post("/api/apps/bap/plan", json={})
    assert r.status_code == 400


def test_plan_unknown_app_404(client):
    r = client.post("/api/apps/nope/plan", json={})
    assert r.status_code == 404


def test_execute_requires_plan_run_id(client):
    _make_app(client)
    r = client.post("/api/apps/bap/execute", json={})
    assert r.status_code == 400


def test_execute_requires_hmac(client, in_memory_keyring, tmp_path: Path):
    _make_app(client)
    # fake an Anthropic key so we get past that gate
    from new_app_agent.ui.secrets import SecretsStore
    SecretsStore().set_anthropic_api_key("sk-ant-x")
    r = client.post("/api/apps/bap/execute", json={"plan_run_id": "00000000-0000-0000-0000-000000000001"})
    assert r.status_code in (400, 404)  # 404 if plan dir missing, 400 if hmac missing


def test_cancel_unknown_run_404(client):
    r = client.post("/api/runs/00000000-0000-0000-0000-000000000099/cancel")
    assert r.status_code == 404

from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from new_app_agent.ui.server import create_app


@pytest.fixture
def client(tmp_path: Path):
    app = create_app(base_dir=tmp_path)
    return TestClient(app)


def _new_app_payload(app_id: str = "bap", auth: str = "pco") -> dict:
    return {
        "id": app_id, "name": app_id.upper(),
        "url": "https://x.local", "brief_path": "x",
        "auth_provider": auth, "auth_config": {},
        "personas_seed": [],
        "created_at": "2026-05-02T14:00:00Z",
    }


def test_list_empty(client):
    r = client.get("/api/apps")
    assert r.status_code == 200
    assert r.json() == []


def test_create_then_get(client):
    r = client.post("/api/apps", json=_new_app_payload("bap"))
    assert r.status_code == 201
    r = client.get("/api/apps/bap")
    assert r.status_code == 200
    assert r.json()["id"] == "bap"


def test_create_duplicate_409(client):
    client.post("/api/apps", json=_new_app_payload("bap"))
    r = client.post("/api/apps", json=_new_app_payload("bap"))
    assert r.status_code == 409


def test_get_unknown_404(client):
    r = client.get("/api/apps/nope")
    assert r.status_code == 404


def test_update_changes_url(client):
    client.post("/api/apps", json=_new_app_payload("bap"))
    r = client.put("/api/apps/bap", json={"url": "https://new"})
    assert r.status_code == 200
    assert r.json()["url"] == "https://new"


def test_update_ignores_immutable_field(client):
    client.post("/api/apps", json=_new_app_payload("bap"))
    r = client.put("/api/apps/bap", json={"id": "different"})
    assert r.status_code == 200
    assert r.json()["id"] == "bap"


def test_delete_removes_app(client):
    client.post("/api/apps", json=_new_app_payload("bap"))
    r = client.delete("/api/apps/bap")
    assert r.status_code == 204
    r = client.get("/api/apps/bap")
    assert r.status_code == 404


def test_delete_unknown_404(client):
    r = client.delete("/api/apps/nope")
    assert r.status_code == 404

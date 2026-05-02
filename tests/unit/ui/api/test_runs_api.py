import json
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from new_app_agent.ui.server import create_app


@pytest.fixture
def client(tmp_path: Path):
    return TestClient(create_app(base_dir=tmp_path))


def _make_app(client):
    client.post("/api/apps", json={
        "id": "bap", "name": "BAP", "url": "https://x", "brief_path": "x",
        "auth_provider": "none", "auth_config": {}, "personas_seed": [],
        "created_at": "2026-05-02T14:00:00Z",
    })


def _seed_run(client, tmp_base: Path, *, html="<h1>x</h1>", md="# x"):
    rid = uuid4()
    run_dir = tmp_base / "runs" / "bap" / str(rid)
    run_dir.mkdir(parents=True)
    (run_dir / "screenshots").mkdir()
    (run_dir / "findings.html").write_text(html, encoding="utf-8")
    (run_dir / "findings.md").write_text(md, encoding="utf-8")
    (run_dir / "run.json").write_text(json.dumps({
        "run_id": str(rid), "app_id": "bap",
        "started_at": "2026-05-02T14:00:00Z",
        "finished_at": "2026-05-02T14:01:00Z",
        "status": "completed",
        "severity_counts": {"critical": 0, "high": 0, "medium": 0, "low": 0},
        "scenario_count": 0,
        "duration_seconds": 60.0,
    }), encoding="utf-8")
    return rid


def test_list_runs_empty(client, tmp_path):
    _make_app(client)
    r = client.get("/api/runs?app_id=bap")
    assert r.status_code == 200
    assert r.json() == []


def test_list_runs_returns_seeded(client, tmp_path):
    _make_app(client)
    rid = _seed_run(client, tmp_path)
    r = client.get("/api/runs?app_id=bap")
    assert len(r.json()) == 1
    assert r.json()[0]["run_id"] == str(rid)


def test_get_run_404(client):
    r = client.get(f"/api/runs/{uuid4()}")
    assert r.status_code == 404


def test_get_run_returns_meta(client, tmp_path):
    _make_app(client)
    rid = _seed_run(client, tmp_path)
    r = client.get(f"/api/runs/{rid}")
    assert r.status_code == 200
    assert r.json()["run_id"] == str(rid)


def test_report_html_serves_file(client, tmp_path):
    _make_app(client)
    rid = _seed_run(client, tmp_path)
    r = client.get(f"/api/runs/{rid}/report.html")
    assert r.status_code == 200
    assert "<h1>x</h1>" in r.text


def test_screenshot_path_traversal_blocked(client, tmp_path):
    _make_app(client)
    rid = _seed_run(client, tmp_path)
    r = client.get(f"/api/runs/{rid}/screenshots/..%2Fevil")
    # Path-traversal: starlette decodes %2F → /, our router rejects.
    assert r.status_code in (400, 404)


def test_stream_unknown_run_404(client):
    r = client.get(f"/api/runs/{uuid4()}/stream")
    assert r.status_code == 404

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


def _seed_plan_only(tmp_base: Path):
    """Create a plan.yaml with no run.json sibling (a saved-but-unexecuted plan)."""
    rid = uuid4()
    run_dir = tmp_base / "runs" / "bap" / str(rid)
    run_dir.mkdir(parents=True)
    (run_dir / "plan.yaml").write_text(
        "version: 1\napp: BAP\ngenerated_at: '2026-05-03T10:00:00Z'\n"
        "personas:\n  - id: a\n    description: A\n    pco_id: ''\n    custom_fields: {}\n"
        "  - id: b\n    description: B\n    pco_id: ''\n    custom_fields: {}\n"
        "scenarios:\n  - id: s01\n    title: t\n    persona: a\n    test_for: [permissions]\n    expected_outcome: ok\n",
        encoding="utf-8",
    )
    return rid


def test_list_saved_plans_empty_returns_empty(client):
    _make_app(client)
    r = client.get("/api/apps/bap/saved-plans")
    assert r.status_code == 200
    assert r.json() == []


def test_list_saved_plans_returns_plan_only_runs(client, tmp_path):
    _make_app(client)
    rid = _seed_plan_only(tmp_path)
    r = client.get("/api/apps/bap/saved-plans")
    assert r.status_code == 200
    body = r.json()
    assert len(body) == 1
    assert body[0]["run_id"] == str(rid)
    assert body[0]["persona_count"] == 2
    assert body[0]["scenario_count"] == 1


def test_list_saved_plans_excludes_executed_runs(client, tmp_path):
    _make_app(client)
    _seed_run(client, tmp_path)  # has run.json — should be excluded
    r = client.get("/api/apps/bap/saved-plans")
    assert r.json() == []


def test_list_saved_plans_unknown_app_404(client):
    r = client.get("/api/apps/nope/saved-plans")
    assert r.status_code == 404


def test_delete_saved_plan_removes_dir(client, tmp_path):
    _make_app(client)
    rid = _seed_plan_only(tmp_path)
    r = client.delete(f"/api/apps/bap/saved-plans/{rid}")
    assert r.status_code == 204
    assert client.get("/api/apps/bap/saved-plans").json() == []


def test_delete_saved_plan_unknown_404(client):
    _make_app(client)
    r = client.delete(f"/api/apps/bap/saved-plans/{uuid4()}")
    assert r.status_code == 404


def test_duplicate_saved_plan_creates_new_run_id(client, tmp_path):
    _make_app(client)
    rid = _seed_plan_only(tmp_path)
    r = client.post(f"/api/apps/bap/saved-plans/{rid}/duplicate")
    assert r.status_code == 201
    new_id = r.json()["run_id"]
    assert new_id != str(rid)
    # Both original and copy should now be listed
    listed = client.get("/api/apps/bap/saved-plans").json()
    ids = {sp["run_id"] for sp in listed}
    assert str(rid) in ids and new_id in ids
    # Both should have identical persona/scenario counts (same source plan)
    by_id = {sp["run_id"]: sp for sp in listed}
    assert by_id[str(rid)]["scenario_count"] == by_id[new_id]["scenario_count"]


def test_duplicate_saved_plan_unknown_404(client):
    _make_app(client)
    r = client.post(f"/api/apps/bap/saved-plans/{uuid4()}/duplicate")
    assert r.status_code == 404


def test_delete_saved_plan_refuses_executed_run(client, tmp_path):
    _make_app(client)
    rid = _seed_run(client, tmp_path)  # has run.json — was executed
    # Add a plan.yaml so list_saved_plans wouldn't pick it up but the delete handler still has to refuse
    (tmp_path / "runs" / "bap" / str(rid) / "plan.yaml").write_text("version: 1\n", encoding="utf-8")
    r = client.delete(f"/api/apps/bap/saved-plans/{rid}")
    assert r.status_code == 409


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

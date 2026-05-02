from datetime import datetime
from pathlib import Path
from uuid import UUID, uuid4

from new_app_agent.models import (
    AuthHealthResult, CleanupResult, Persona, RunMetadata, RunResult,
    Scenario, ScenarioResult, ScenarioStatus, TestCategory, TestPlan,
)
from new_app_agent.ui.run_artifacts import RunArtifacts


def _sample_run() -> RunResult:
    plan = TestPlan(
        version=1, app="bap", brief_path="b", target_url="https://x",
        generated_at=datetime(2026, 5, 2, 14, 0, 0),
        personas=[Persona(id="admin", description="x", pco_id="1", custom_fields={})],
        scenarios=[Scenario(id="s01", title="x", persona="admin",
                            test_for=[TestCategory.UI_BREAKAGE], expected_outcome="x")],
    )
    return RunResult(
        metadata=RunMetadata(
            run_id=uuid4(), app="bap", brief_path="b", target_url="https://x",
            started_at=datetime(2026, 5, 2, 14, 0, 0),
            finished_at=datetime(2026, 5, 2, 14, 1, 0),
            duration_seconds=60.0,
        ),
        auth_health=[AuthHealthResult(persona_id="admin", success=True)],
        scenario_results=[ScenarioResult(scenario_id="s01", status=ScenarioStatus.PASS, summary="ok")],
        cleanup=CleanupResult(success=True, deleted_counts={}),
        plan=plan,
    )


def test_artifacts_creates_run_directory(tmp_path: Path):
    art = RunArtifacts(base_dir=tmp_path)
    run_id = uuid4()
    path = art.run_dir(app_id="bap", run_id=run_id)
    assert "bap" in str(path)
    art.ensure_run_dir(app_id="bap", run_id=run_id)
    assert path.exists()


def test_save_and_load_run(tmp_path: Path):
    art = RunArtifacts(base_dir=tmp_path)
    run = _sample_run()
    art.save_run("bap", run, html="<html></html>", md="# md")
    loaded = art.load_run_meta("bap", run.metadata.run_id)
    assert loaded["status"] == "completed"
    assert loaded["app_id"] == "bap"
    assert (art.run_dir(app_id="bap", run_id=run.metadata.run_id) / "findings.html").exists()


def test_list_runs_for_app(tmp_path: Path):
    art = RunArtifacts(base_dir=tmp_path)
    r1 = _sample_run()
    r2 = _sample_run()
    art.save_run("bap", r1, html="x", md="x")
    art.save_run("bap", r2, html="x", md="x")
    runs = art.list_runs("bap")
    assert len(runs) == 2


def test_list_runs_returns_empty_for_unknown_app(tmp_path: Path):
    art = RunArtifacts(base_dir=tmp_path)
    assert art.list_runs("nope") == []


def test_save_plan(tmp_path: Path):
    art = RunArtifacts(base_dir=tmp_path)
    rid = uuid4()
    art.save_plan_yaml("bap", rid, yaml_text="version: 1\napp: x\n")
    p = art.run_dir(app_id="bap", run_id=rid) / "plan.yaml"
    assert p.exists()
    assert "version: 1" in p.read_text()

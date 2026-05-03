from datetime import datetime
from unittest.mock import MagicMock
from uuid import UUID

from new_app_agent.models import (
    AuthHealthResult,
    CleanupResult,
    Finding,
    Persona,
    RunMetadata,
    RunResult,
    Scenario,
    ScenarioResult,
    ScenarioStatus,
    Severity,
    TestCategory,
    TestPlan,
)
from new_app_agent.reporter import generate_executive_summary


def _run() -> RunResult:
    plan = TestPlan(
        version=1, app="x", brief_path="./b.md", target_url="https://x.local",
        generated_at=datetime(2026, 5, 1, 14, 0, 0),
        personas=[Persona(id="a", description="a", pco_id="1", custom_fields={})],
        scenarios=[Scenario(id="s01", title="x", persona="a",
                            test_for=[TestCategory.UI_BREAKAGE], expected_outcome="x")],
    )
    return RunResult(
        metadata=RunMetadata(run_id=UUID(int=1), app="x", brief_path="./b.md",
                             target_url="https://x.local",
                             started_at=datetime(2026, 5, 1, 14, 0, 0),
                             finished_at=datetime(2026, 5, 1, 14, 1, 0),
                             duration_seconds=60.0),
        auth_health=[AuthHealthResult(persona_id="a", success=True)],
        scenario_results=[ScenarioResult(scenario_id="s01", status=ScenarioStatus.PASS,
                                         summary="ok", log=[], findings=[])],
        cleanup=CleanupResult(success=True, deleted_counts={}),
        plan=plan,
    )


def _stub_response(payload: dict):
    block = MagicMock()
    block.type = "tool_use"
    block.name = "emit_summary"
    block.input = payload
    resp = MagicMock()
    resp.content = [block]
    return resp


def test_generate_executive_summary_returns_structured_decision():
    client = MagicMock()
    client.messages.create.return_value = _stub_response({
        "headline": "All scenarios passed.",
        "launch_decision": "READY",
        "decision_rationale": "1/1 scenarios pass; auth + cleanup OK.",
        "blockers": [],
        "what_worked": ["s01: smoke flow"],
        "not_tested": [],
        "notable": [],
        "next_steps": [],
    })
    out = generate_executive_summary(
        client=client, run=_run(), model="claude-opus-4-7"
    )
    assert out.launch_decision == "READY"
    assert out.headline == "All scenarios passed."
    assert out.what_worked == ["s01: smoke flow"]
    client.messages.create.assert_called_once()


def test_generate_executive_summary_falls_back_when_malformed():
    client = MagicMock()
    bad = MagicMock()
    bad.content = []  # no tool_use block
    client.messages.create.return_value = bad
    out = generate_executive_summary(
        client=client, run=_run(), model="claude-opus-4-7"
    )
    assert out.launch_decision == "NEEDS RE-RUN"
    assert "unavailable" in out.headline.lower()

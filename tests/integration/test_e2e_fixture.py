import os
from pathlib import Path
from unittest.mock import MagicMock, patch
from uuid import UUID

import pytest
import yaml

from click.testing import CliRunner

from new_app_agent.cli import main


def _make_anthropic_response(blocks):
    resp = MagicMock()
    resp.content = blocks
    resp.stop_reason = "tool_use"
    return resp


def _tu(name: str, args: dict, tu_id: str = "tu_1"):
    b = MagicMock()
    b.type = "tool_use"
    b.name = name
    b.input = args
    b.id = tu_id
    return b


@pytest.fixture
def planner_response():
    return _make_anthropic_response([_tu("emit_plan", {
        "app": "Fixture App",
        "personas": [
            {"id": "applicant", "description": "Applicant", "custom_fields": {"role": "applicant"}},
            {"id": "admin", "description": "Admin", "custom_fields": {"role": "admin"}},
        ],
        "scenarios": [
            {"id": "s01_create_request", "title": "Applicant creates a request",
             "persona": "applicant", "test_for": ["data_correctness"],
             "expected_outcome": "Request is created and visible at /requests/<id>"},
        ],
        "concerns": [],
    })])


@pytest.fixture
def scenario_responses():
    # The executor sub-agent: just call end_scenario(pass) immediately.
    return [
        _make_anthropic_response([_tu(
            "end_scenario", {"status": "pass", "summary": "smoke pass"}, "tu_end"
        )])
    ]


@pytest.fixture
def reporter_response():
    return _make_anthropic_response([_tu(
        "emit_summary", {"executive_summary": "Smoke run passed."}, "tu_sum"
    )])


def test_plan_then_execute_against_fixture(
    fixture_app_url, planner_response, scenario_responses, reporter_response, tmp_path, monkeypatch
):
    brief = Path("tests/fixtures/briefs/fixture-app-brief.md").read_text(encoding="utf-8")
    brief_path = tmp_path / "brief.md"
    brief_path.write_text(brief, encoding="utf-8")
    plan_path = tmp_path / "test-plan.yaml"

    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-x")
    monkeypatch.setenv("TEST_MODE_HMAC_SECRET", "test-secret")

    # First: run plan with mocked Claude.
    fake_client = MagicMock()
    fake_client.messages.create.return_value = planner_response
    with patch("new_app_agent.cli.anthropic.Anthropic", return_value=fake_client):
        runner = CliRunner()
        r = runner.invoke(main, [
            "plan",
            "--brief", str(brief_path),
            "--url", fixture_app_url,
            "--out", str(plan_path),
        ])
    assert r.exit_code == 0, r.output
    assert plan_path.exists()

    # Edit plan to fill in pco_id with login_as values.
    raw = yaml.safe_load(plan_path.read_text())
    for p in raw["personas"]:
        p["pco_id"] = "u_" + p["id"]  # u_applicant / u_admin
    plan_path.write_text(yaml.safe_dump(raw, sort_keys=False))

    # Second: run execute with mocked Claude (planner+scenario+reporter responses).
    monkeypatch.chdir(tmp_path)
    out_prefix = "findings-fixture"
    fake_client2 = MagicMock()
    fake_client2.messages.create.side_effect = [*scenario_responses, reporter_response]
    with patch("new_app_agent.cli.anthropic.Anthropic", return_value=fake_client2):
        r = runner.invoke(main, [
            "execute",
            "--plan", str(plan_path),
            "--brief", str(brief_path),
            "--out-prefix", out_prefix,
            "--fixture",
        ])
    assert r.exit_code == 0, r.output
    html = (tmp_path / f"{out_prefix}.html").read_text(encoding="utf-8")
    assert "Fixture App" in html
    assert "Smoke run passed." in html

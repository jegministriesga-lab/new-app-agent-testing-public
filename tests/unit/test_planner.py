import json
from datetime import datetime
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from new_app_agent.models import PlannerOutput, TestCategory, TestPlan
from new_app_agent.planner import PlannerError, plan_from_brief


def _stub_planner_output() -> dict:
    return {
        "app": "Sample App",
        "personas": [
            {"id": "applicant", "description": "Submitter", "custom_fields": {"role": "applicant"}},
            {"id": "admin", "description": "Admin", "custom_fields": {"role": "admin"}},
        ],
        "scenarios": [
            {
                "id": "s01_submit",
                "title": "Applicant submits a request",
                "persona": "applicant",
                "test_for": ["data_correctness", "server_errors"],
                "expected_outcome": "Request appears in admin queue",
            },
            {
                "id": "s10_block_admin",
                "title": "Applicant blocked from admin",
                "persona": "applicant",
                "test_for": ["permissions"],
                "expected_outcome": "403",
            },
        ],
        "concerns": [],
    }


def _mock_anthropic_response(payload: dict):
    """Build a fake Anthropic Messages response carrying a tool_use block."""
    block = MagicMock()
    block.type = "tool_use"
    block.name = "emit_plan"
    block.input = payload
    resp = MagicMock()
    resp.content = [block]
    resp.stop_reason = "tool_use"
    return resp


def _wire_streaming_mock(fake_client: MagicMock, payload: dict) -> None:
    """Configure fake_client.messages.stream(...) to behave like the real SDK ctx mgr."""
    response = _mock_anthropic_response(payload)
    stream_obj = MagicMock()
    stream_obj.__enter__ = MagicMock(return_value=stream_obj)
    stream_obj.__exit__ = MagicMock(return_value=False)
    stream_obj.__iter__ = MagicMock(return_value=iter([]))
    stream_obj.get_final_message = MagicMock(return_value=response)
    fake_client.messages.stream.return_value = stream_obj


def test_plan_from_brief_happy_path(tmp_path: Path):
    brief = tmp_path / "brief.md"
    brief.write_text("## Permissions\n- admin only on /admin\n", encoding="utf-8")
    fake_client = MagicMock()
    _wire_streaming_mock(fake_client, _stub_planner_output())
    plan = plan_from_brief(
        client=fake_client,
        brief_path=brief,
        target_url="https://x.local",
        app_name_hint="Sample App",
        focus=None,
        model="claude-opus-4-7",
    )
    assert isinstance(plan, TestPlan)
    assert len(plan.personas) == 2
    assert plan.personas[0].pco_id == ""  # operator fills in later
    assert TestCategory.PERMISSIONS in plan.scenarios[1].test_for


def test_plan_rejects_missing_permissions_brief(tmp_path: Path):
    brief = tmp_path / "brief.md"
    brief.write_text("# App\nNo permissions section.", encoding="utf-8")
    fake_client = MagicMock()
    payload = _stub_planner_output()
    payload["concerns"] = ["BRIEF_LACKS_PERMISSIONS"]
    payload["personas"] = []
    payload["scenarios"] = []
    _wire_streaming_mock(fake_client, payload)
    with pytest.raises(PlannerError, match="permissions"):
        plan_from_brief(
            client=fake_client, brief_path=brief, target_url="https://x.local",
            app_name_hint="x", focus=None, model="claude-opus-4-7",
        )


def test_focus_filter_drops_non_matching(tmp_path: Path):
    brief = tmp_path / "brief.md"
    brief.write_text("## Permissions\n- admin only", encoding="utf-8")
    fake_client = MagicMock()
    _wire_streaming_mock(fake_client, _stub_planner_output())
    plan = plan_from_brief(
        client=fake_client, brief_path=brief, target_url="https://x.local",
        app_name_hint="x", focus="block_admin", model="claude-opus-4-7",
    )
    ids = {s.id for s in plan.scenarios}
    assert ids == {"s10_block_admin"}

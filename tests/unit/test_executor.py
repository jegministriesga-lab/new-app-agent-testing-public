from unittest.mock import MagicMock, patch
from datetime import datetime

import pytest

from new_app_agent.executor import run_scenario
from new_app_agent.models import (
    Persona,
    Scenario,
    ScenarioStatus,
    TestCategory,
    TestPlan,
)


def _scenario():
    return Scenario(
        id="s01",
        title="Applicant submits a request",
        persona="applicant",
        test_for=[TestCategory.DATA_CORRECTNESS],
        expected_outcome="Record persists",
    )


def _persona():
    return Persona(id="applicant", description="x", pco_id="u1", custom_fields={})


def _make_anthropic_response(blocks):
    resp = MagicMock()
    resp.content = blocks
    resp.stop_reason = "tool_use"
    return resp


def _tool_use_block(name: str, args: dict, tu_id: str = "tu_1"):
    b = MagicMock()
    b.type = "tool_use"
    b.name = name
    b.input = args
    b.id = tu_id
    return b


def _text_block(text: str):
    b = MagicMock()
    b.type = "text"
    b.text = text
    return b


def test_run_scenario_pass(monkeypatch):
    """Sub-agent calls observe then end_scenario(pass)."""
    fake_client = MagicMock()
    obs_resp = _make_anthropic_response([_tool_use_block("browser_observe", {}, "t1")])
    end_resp = _make_anthropic_response([
        _tool_use_block("end_scenario", {"status": "pass", "summary": "ok"}, "t2")
    ])
    fake_client.messages.create.side_effect = [obs_resp, end_resp]

    fake_session = MagicMock()
    fake_session.observe.return_value = {
        "url": "https://x.local/", "title": "x", "page_text": "",
        "interactive_elements": [], "console_errors": [], "network_errors": [],
    }

    result = run_scenario(
        client=fake_client,
        scenario=_scenario(),
        persona=_persona(),
        target_url="https://x.local",
        brief_text="brief",
        session=fake_session,
        model="claude-sonnet-4-6",
    )
    assert result.status == ScenarioStatus.PASS
    assert result.summary == "ok"


def test_run_scenario_records_finding_then_fails(monkeypatch):
    fake_client = MagicMock()
    finding_call = _tool_use_block(
        "record_finding",
        {"severity": "critical", "category": "ui_breakage",
         "title": "x", "description": "y"},
        "t1",
    )
    end_call = _tool_use_block(
        "end_scenario", {"status": "fail", "summary": "broken"}, "t2"
    )
    fake_client.messages.create.side_effect = [
        _make_anthropic_response([finding_call]),
        _make_anthropic_response([end_call]),
    ]
    fake_session = MagicMock()
    fake_session.observe.return_value = {
        "url": "https://x.local/", "title": "x", "page_text": "",
        "interactive_elements": [], "console_errors": [], "network_errors": [],
    }
    fake_session.screenshot.return_value = b"\x89PNGfake"

    result = run_scenario(
        client=fake_client, scenario=_scenario(), persona=_persona(),
        target_url="https://x.local", brief_text="b", session=fake_session,
        model="claude-sonnet-4-6",
    )
    assert result.status == ScenarioStatus.FAIL
    assert len(result.findings) == 1
    assert result.findings[0].title == "x"


def test_run_scenario_inconclusive_after_max_tool_errors(monkeypatch):
    fake_client = MagicMock()
    bad = _tool_use_block("does_not_exist", {}, "t1")
    fake_client.messages.create.return_value = _make_anthropic_response([bad])
    fake_session = MagicMock()
    fake_session.observe.return_value = {
        "url": "https://x.local/", "title": "x", "page_text": "",
        "interactive_elements": [], "console_errors": [], "network_errors": [],
    }
    result = run_scenario(
        client=fake_client, scenario=_scenario(), persona=_persona(),
        target_url="https://x.local", brief_text="b", session=fake_session,
        model="claude-sonnet-4-6", max_iterations=5,
    )
    assert result.status == ScenarioStatus.INCONCLUSIVE


import pytest
from unittest.mock import MagicMock
from new_app_agent.ui.events import EventEmitter, ScenarioStartEvent, ScenarioEndEvent


@pytest.mark.asyncio
async def test_run_scenario_emits_start_and_end_events(monkeypatch):
    """When an event_emitter is passed, run_scenario emits start + end."""
    import asyncio

    fake_client = MagicMock()
    end_resp = _make_anthropic_response([
        _tool_use_block("end_scenario", {"status": "pass", "summary": "ok"}, "t1")
    ])
    fake_client.messages.create.return_value = end_resp

    fake_session = MagicMock()
    fake_session.observe.return_value = {
        "url": "https://x.local/", "title": "x", "page_text": "",
        "interactive_elements": [], "console_errors": [], "network_errors": [],
    }

    emitter = EventEmitter()
    queue = emitter.subscribe()

    # Run on a worker thread so the loop is the current loop.
    result = await asyncio.to_thread(
        run_scenario,
        client=fake_client,
        scenario=_scenario(),
        persona=_persona(),
        target_url="https://x.local",
        brief_text="b",
        session=fake_session,
        model="claude-sonnet-4-6",
        event_emitter=emitter,
    )
    assert result.status.value == "pass"

    # Drain the queue with a short timeout.
    received: list = []
    while True:
        try:
            ev = await asyncio.wait_for(queue.get(), timeout=0.5)
        except asyncio.TimeoutError:
            break
        if ev is None:
            break
        received.append(ev)

    types = {type(e).__name__ for e in received}
    assert "ScenarioStartEvent" in types
    assert "ScenarioEndEvent" in types

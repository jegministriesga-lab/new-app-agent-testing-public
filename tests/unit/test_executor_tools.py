from unittest.mock import MagicMock

import pytest

from new_app_agent.executor_tools import _Done, ToolDispatcher


def _stub_session():
    s = MagicMock()
    s.observe.return_value = {"console_errors": [], "network_errors": []}
    s.screenshot.return_value = b"\x89PNGfake"
    s.page.url = "https://x.local/"
    return s


def test_dispatch_unknown_tool_returns_error():
    d = ToolDispatcher(session=_stub_session(), persona_id="a", scenario_id="s01")
    out = d.dispatch("does_not_exist", {})
    assert "error" in out


def test_record_finding_appends():
    d = ToolDispatcher(session=_stub_session(), persona_id="a", scenario_id="s01")
    d.dispatch("record_finding", {
        "severity": "high", "category": "ui_breakage",
        "title": "x", "description": "y",
    })
    assert len(d.findings) == 1


def test_end_scenario_raises_done():
    d = ToolDispatcher(session=_stub_session(), persona_id="a", scenario_id="s01")
    with pytest.raises(_Done) as ei:
        d.dispatch("end_scenario", {"status": "pass", "summary": "ok"})
    assert ei.value.status == "pass"


def test_tool_error_returned_for_self_correction():
    sess = _stub_session()
    sess.click.side_effect = ValueError("element_id 99 not found")
    d = ToolDispatcher(session=sess, persona_id="a", scenario_id="s01")
    out = d.dispatch("browser_click", {"element_id": 99})
    assert "ValueError" in out["error"]

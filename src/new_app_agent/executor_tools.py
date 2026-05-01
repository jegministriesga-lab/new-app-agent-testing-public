"""Anthropic tool definitions + dispatch for executor sub-agents."""

from __future__ import annotations

import base64
from typing import Any

from .browser_tools import BrowserSession
from .models import Evidence, Finding, Severity, TestCategory


TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "browser_navigate",
        "description": "Navigate to a URL.",
        "input_schema": {
            "type": "object",
            "properties": {"url": {"type": "string"}},
            "required": ["url"],
            "additionalProperties": False,
        },
    },
    {
        "name": "browser_observe",
        "description": "Get a structured snapshot of the current page.",
        "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "browser_click",
        "description": "Click an interactive element by its id from the most recent observation.",
        "input_schema": {
            "type": "object",
            "properties": {"element_id": {"type": "integer"}},
            "required": ["element_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "browser_fill",
        "description": "Fill an input element by id with a string value.",
        "input_schema": {
            "type": "object",
            "properties": {
                "element_id": {"type": "integer"},
                "value": {"type": "string"},
            },
            "required": ["element_id", "value"],
            "additionalProperties": False,
        },
    },
    {
        "name": "browser_wait_for",
        "description": "Wait until text appears on the page (up to 5 seconds).",
        "input_schema": {
            "type": "object",
            "properties": {"text": {"type": "string"}},
            "required": ["text"],
            "additionalProperties": False,
        },
    },
    {
        "name": "browser_screenshot",
        "description": "Take a screenshot of the current page; returned as base64.",
        "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "record_finding",
        "description": "Record a finding about a defect or unexpected behavior.",
        "input_schema": {
            "type": "object",
            "properties": {
                "severity": {"type": "string", "enum": [s.value for s in Severity]},
                "category": {"type": "string", "enum": [c.value for c in TestCategory]},
                "title": {"type": "string"},
                "description": {"type": "string"},
                "include_screenshot": {"type": "boolean", "default": False},
                "repro_steps": {"type": "array", "items": {"type": "string"}, "default": []},
            },
            "required": ["severity", "category", "title", "description"],
            "additionalProperties": False,
        },
    },
    {
        "name": "end_scenario",
        "description": "Terminate the scenario with a final status and one-line summary.",
        "input_schema": {
            "type": "object",
            "properties": {
                "status": {"type": "string", "enum": ["pass", "fail", "inconclusive"]},
                "summary": {"type": "string"},
            },
            "required": ["status", "summary"],
            "additionalProperties": False,
        },
    },
]


class _Done(Exception):
    """Raised when end_scenario is called; carries the final status + summary."""
    def __init__(self, status: str, summary: str):
        self.status = status
        self.summary = summary


class ToolDispatcher:
    """Executes tool calls from a Claude tool-use loop and accumulates state."""

    def __init__(
        self, *, session: BrowserSession, persona_id: str, scenario_id: str
    ) -> None:
        self.session = session
        self.persona_id = persona_id
        self.scenario_id = scenario_id
        self.findings: list[Finding] = []
        self.log: list[str] = []

    def dispatch(self, name: str, args: dict[str, Any]) -> Any:
        self.log.append(f"{name}({args})")
        method = getattr(self, f"_{name}", None)
        if method is None:
            return {"error": f"unknown tool: {name}"}
        try:
            return method(**args)
        except _Done:
            raise
        except Exception as e:  # tool-level error returned to Claude for self-correction
            return {"error": f"{type(e).__name__}: {e}"}

    def _browser_navigate(self, url: str):
        self.session.navigate(url)
        return {"ok": True, "url": self.session.page.url}

    def _browser_observe(self):
        return self.session.observe()

    def _browser_click(self, element_id: int):
        self.session.click(element_id)
        return {"ok": True}

    def _browser_fill(self, element_id: int, value: str):
        self.session.fill(element_id, value)
        return {"ok": True}

    def _browser_screenshot(self):
        png = self.session.screenshot()
        return {"screenshot_b64": base64.b64encode(png).decode("ascii")}

    def _browser_wait_for(self, text: str):
        self.session.wait_for(text)
        return {"ok": True}

    def _record_finding(
        self,
        *,
        severity: str,
        category: str,
        title: str,
        description: str,
        include_screenshot: bool = False,
        repro_steps: list[str] | None = None,
    ):
        snap = self.session.observe()
        ev = Evidence(
            screenshot_b64=base64.b64encode(self.session.screenshot()).decode("ascii")
            if include_screenshot
            else None,
            console_errors=list(snap["console_errors"]),
            network_errors=list(snap["network_errors"]),
            repro_steps=list(repro_steps or []),
        )
        f = Finding(
            severity=Severity(severity),
            category=TestCategory(category),
            title=title,
            description=description,
            persona_id=self.persona_id,
            scenario_id=self.scenario_id,
            evidence=ev,
        )
        self.findings.append(f)
        return {"ok": True}

    def _end_scenario(self, *, status: str, summary: str):
        raise _Done(status, summary)

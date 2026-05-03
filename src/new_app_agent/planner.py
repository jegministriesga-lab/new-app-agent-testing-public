"""Phase 1 — read a brief, call Claude, return a TestPlan."""

from __future__ import annotations

from datetime import datetime, timezone
from importlib.resources import files
from pathlib import Path
from typing import Any, Optional, TYPE_CHECKING

import anthropic

from .models import (
    Concern,
    Persona,
    PlannerOutput,
    Scenario,
    TestPlan,
)
from .ui.events import _emit_sync, _phase_event

if TYPE_CHECKING:
    from .ui.events import EventEmitter


class PlannerError(RuntimeError):
    pass


_PLANNER_TOOL = {
    "name": "emit_plan",
    "description": "Emit the structured test plan.",
    "input_schema": PlannerOutput.model_json_schema(),
}


def _system_prompt() -> str:
    return (files("new_app_agent.prompts") / "planner_system.md").read_text(
        encoding="utf-8"
    )


def _extract_tool_input(response: Any) -> dict:
    for block in response.content:
        if getattr(block, "type", None) == "tool_use" and block.name == "emit_plan":
            return block.input
    raise PlannerError("planner did not produce a tool_use block")


def _user_prompt(brief_text: str, target_url: str, app_name_hint: str, focus: Optional[str]) -> str:
    focus_block = f"\n\nFocus filter (only include scenarios matching this): {focus}\n" if focus else ""
    return (
        f"App name: {app_name_hint}\n"
        f"Target URL: {target_url}\n"
        f"{focus_block}\n"
        f"--- BRIEF ---\n{brief_text}\n--- END BRIEF ---"
    )


def plan_from_brief(
    *,
    client: anthropic.Anthropic,
    brief_path: Path,
    target_url: str,
    app_name_hint: str,
    focus: Optional[str],
    model: str,
    event_emitter: "Optional[EventEmitter]" = None,
) -> TestPlan:
    _emit_sync(event_emitter, _phase_event("planning", f"reading brief {brief_path.name}"))
    brief_text = brief_path.read_text(encoding="utf-8")
    with client.messages.stream(
        model=model,
        max_tokens=32768,
        system=_system_prompt(),
        tools=[_PLANNER_TOOL],
        tool_choice={"type": "tool", "name": "emit_plan"},
        messages=[{"role": "user", "content": _user_prompt(brief_text, target_url, app_name_hint, focus)}],
    ) as stream:
        for _ in stream:
            pass
        response = stream.get_final_message()
    if response.stop_reason == "max_tokens":
        raise PlannerError(
            "Planner output truncated by max_tokens. Even at 32k output tokens the "
            "brief produced more personas/scenarios than fit. Split the brief into "
            "smaller scopes (e.g. one brief per major workflow) or switch the planner "
            "model to Sonnet (CLAUDE_MODEL env var) which supports 64k output."
        )
    raw = _extract_tool_input(response)
    try:
        output = PlannerOutput.model_validate(raw)
    except Exception as e:
        import json as _json
        keys = list(raw.keys()) if isinstance(raw, dict) else type(raw).__name__
        n_personas = len(raw.get("personas", [])) if isinstance(raw, dict) else "?"
        n_scenarios = len(raw.get("scenarios", [])) if isinstance(raw, dict) else "?"
        raise PlannerError(
            f"Planner output failed schema validation. "
            f"stop_reason={response.stop_reason!r}, top-level keys={keys}, "
            f"personas={n_personas}, scenarios={n_scenarios}. Underlying error: {e}"
        ) from e

    if "BRIEF_LACKS_PERMISSIONS" in output.concerns:
        raise PlannerError(
            "Brief does not specify permissions. Add a permissions section and retry."
        )
    if not output.personas:
        raise PlannerError("Planner produced no personas.")
    if not output.scenarios:
        raise PlannerError("Planner produced no scenarios.")

    scenarios = output.scenarios
    if focus:
        focus_norm = focus.strip().lower()
        scenarios = [s for s in scenarios if focus_norm in s.id.lower() or focus_norm in s.title.lower()]
        if not scenarios:
            raise PlannerError(f"--focus '{focus}' matched no scenarios")

    return TestPlan(
        version=1,
        app=output.app,
        brief_path=str(brief_path),
        target_url=target_url,
        generated_at=datetime.now(timezone.utc),
        personas=[
            Persona(
                id=p.id,
                description=p.description,
                pco_id="",
                custom_fields=p.custom_fields,
            )
            for p in output.personas
        ],
        scenarios=[
            Scenario(
                id=s.id,
                title=s.title,
                persona=s.persona,
                test_for=s.test_for,
                expected_outcome=s.expected_outcome,
            )
            for s in scenarios
        ],
        concerns=[Concern(text=c) for c in output.concerns if c != "BRIEF_LACKS_PERMISSIONS"],
    )

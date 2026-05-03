"""Phase 3 — Claude-driven executive summary; deterministic rendering elsewhere."""

from __future__ import annotations

import logging
from importlib.resources import files
from typing import Optional, TYPE_CHECKING

import anthropic
from pydantic import BaseModel, ConfigDict

from pydantic import Field

from .models import RunResult
from .ui.events import _emit_sync, PhaseEvent

if TYPE_CHECKING:
    from .ui.events import EventEmitter

log = logging.getLogger(__name__)


class ExecutiveSummary(BaseModel):
    """Structured pre-launch decision report. Replaces the old free-form prose."""
    model_config = ConfigDict(extra="forbid")
    headline: str
    launch_decision: str  # "READY" | "NOT READY" | "NEEDS RE-RUN"
    decision_rationale: str
    blockers: list[str] = Field(default_factory=list)
    what_worked: list[str] = Field(default_factory=list)
    not_tested: list[str] = Field(default_factory=list)
    notable: list[str] = Field(default_factory=list)
    next_steps: list[str] = Field(default_factory=list)


# Legacy alias retained so that older callers / tests that destructure
# `executive_summary` keep working until they migrate.
_SummaryOut = ExecutiveSummary


_TOOL = {
    "name": "emit_summary",
    "description": "Emit the structured pre-launch decision report.",
    "input_schema": ExecutiveSummary.model_json_schema(),
}


def _system() -> str:
    return (files("new_app_agent.prompts") / "reporter_system.md").read_text(
        encoding="utf-8"
    )


def _fallback_summary(reason: str) -> ExecutiveSummary:
    return ExecutiveSummary(
        headline=f"Summary unavailable: {reason}",
        launch_decision="NEEDS RE-RUN",
        decision_rationale="The reporter call failed; see findings list below for raw data.",
    )


def generate_executive_summary(
    *,
    client: anthropic.Anthropic,
    run: RunResult,
    model: str,
    event_emitter: "Optional[EventEmitter]" = None,
) -> ExecutiveSummary:
    _emit_sync(event_emitter, PhaseEvent(phase="reporting", message="generating summary"))
    payload = run.model_dump_json()
    try:
        resp = client.messages.create(
            model=model,
            max_tokens=2048,
            system=_system(),
            tools=[_TOOL],
            tool_choice={"type": "tool", "name": "emit_summary"},
            messages=[{"role": "user", "content": payload}],
        )
        for block in resp.content:
            if getattr(block, "type", None) == "tool_use" and block.name == "emit_summary":
                return ExecutiveSummary.model_validate(block.input)
    except Exception as e:  # pragma: no cover — defensive
        log.warning("reporter Claude call failed: %s", e)
        return _fallback_summary(f"Claude call failed ({type(e).__name__})")
    return _fallback_summary("model emitted no tool call")

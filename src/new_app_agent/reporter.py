"""Phase 3 — Claude-driven executive summary; deterministic rendering elsewhere."""

from __future__ import annotations

import logging
from importlib.resources import files
from typing import Optional, TYPE_CHECKING

import anthropic
from pydantic import BaseModel, ConfigDict

from .models import RunResult
from .ui.events import _emit_sync, PhaseEvent

if TYPE_CHECKING:
    from .ui.events import EventEmitter

log = logging.getLogger(__name__)


class _SummaryOut(BaseModel):
    model_config = ConfigDict(extra="forbid")
    executive_summary: str


_TOOL = {
    "name": "emit_summary",
    "description": "Emit the executive summary.",
    "input_schema": _SummaryOut.model_json_schema(),
}


def _system() -> str:
    return (files("new_app_agent.prompts") / "reporter_system.md").read_text(
        encoding="utf-8"
    )


def generate_executive_summary(
    *,
    client: anthropic.Anthropic,
    run: RunResult,
    model: str,
    event_emitter: "Optional[EventEmitter]" = None,
) -> str:
    _emit_sync(event_emitter, PhaseEvent(phase="reporting", message="generating summary"))
    payload = run.model_dump_json()
    try:
        resp = client.messages.create(
            model=model,
            max_tokens=1024,
            system=_system(),
            tools=[_TOOL],
            tool_choice={"type": "tool", "name": "emit_summary"},
            messages=[{"role": "user", "content": payload}],
        )
        for block in resp.content:
            if getattr(block, "type", None) == "tool_use" and block.name == "emit_summary":
                out = _SummaryOut.model_validate(block.input)
                return out.executive_summary
    except Exception as e:  # pragma: no cover — defensive
        log.warning("reporter Claude call failed: %s", e)
    return "Summary unavailable — see findings list below."

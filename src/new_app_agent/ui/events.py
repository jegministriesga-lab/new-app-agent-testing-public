"""Progress events emitted during plan/execute runs."""

from __future__ import annotations

import asyncio
from typing import Literal, Optional, Union

from pydantic import BaseModel, ConfigDict, Field


class _BaseEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: str


class PhaseEvent(_BaseEvent):
    type: Literal["phase"] = "phase"
    phase: str
    message: str


class ScenarioStartEvent(_BaseEvent):
    type: Literal["scenario_start"] = "scenario_start"
    scenario_id: str
    title: str


class ScenarioEndEvent(_BaseEvent):
    type: Literal["scenario_end"] = "scenario_end"
    scenario_id: str
    status: str  # pass|fail|inconclusive
    summary: str


class ToolCallEvent(_BaseEvent):
    type: Literal["tool_call"] = "tool_call"
    scenario_id: str
    tool: str
    args: dict


class CleanupEvent(_BaseEvent):
    type: Literal["cleanup"] = "cleanup"
    success: bool
    deleted: dict[str, int] = Field(default_factory=dict)
    error: Optional[str] = None


class DoneEvent(_BaseEvent):
    type: Literal["done"] = "done"
    status: str  # completed|failed|cancelled
    severity_counts: dict[str, int]


class ErrorEvent(_BaseEvent):
    type: Literal["error"] = "error"
    message: str


ProgressEvent = Union[
    PhaseEvent,
    ScenarioStartEvent,
    ScenarioEndEvent,
    ToolCallEvent,
    CleanupEvent,
    DoneEvent,
    ErrorEvent,
]


class EventEmitter:
    """Async pub-sub channel; subscribers get an asyncio.Queue."""

    def __init__(self) -> None:
        self._subscribers: list[asyncio.Queue] = []
        self._closed = False
        # Capture the running loop at construction time so _emit_sync can
        # schedule coroutines onto it from worker threads.
        try:
            self._loop: Optional[asyncio.AbstractEventLoop] = asyncio.get_running_loop()
        except RuntimeError:
            self._loop = None

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue()
        self._subscribers.append(q)
        if self._closed:
            q.put_nowait(None)
        return q

    async def emit(self, event: ProgressEvent) -> None:
        if self._closed:
            return
        for q in self._subscribers:
            await q.put(event)

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        for q in self._subscribers:
            await q.put(None)


def _phase_event(phase: str, message: str) -> PhaseEvent:
    """Convenience constructor for PhaseEvent."""
    return PhaseEvent(phase=phase, message=message)


def _emit_sync(emitter: "Optional[EventEmitter]", event: ProgressEvent) -> None:
    """Schedule emission from sync code that runs inside an asyncio.to_thread.

    The emitter captures its event loop at construction time; we post the
    coroutine onto that loop via run_coroutine_threadsafe so the event lands
    in the event loop that owns the subscribers' asyncio.Queue objects.
    """
    if emitter is None:
        return
    loop = emitter._loop
    if loop is None or not loop.is_running():
        return
    asyncio.run_coroutine_threadsafe(emitter.emit(event), loop)

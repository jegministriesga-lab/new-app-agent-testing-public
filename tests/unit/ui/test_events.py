import asyncio

import pytest

from new_app_agent.ui.events import (
    DoneEvent,
    EventEmitter,
    PhaseEvent,
    ScenarioStartEvent,
    ScenarioEndEvent,
    ToolCallEvent,
    ProgressEvent,
)


def test_phase_event_serializes():
    e = PhaseEvent(phase="auth_health_check", message="checking admin...")
    d = e.model_dump()
    assert d["type"] == "phase"
    assert d["phase"] == "auth_health_check"


@pytest.mark.asyncio
async def test_emitter_broadcasts_to_subscribers():
    emitter = EventEmitter()
    queue = emitter.subscribe()
    await emitter.emit(PhaseEvent(phase="x", message="y"))
    received = await asyncio.wait_for(queue.get(), timeout=1.0)
    assert isinstance(received, PhaseEvent)
    assert received.phase == "x"


@pytest.mark.asyncio
async def test_emitter_supports_multiple_subscribers():
    emitter = EventEmitter()
    q1 = emitter.subscribe()
    q2 = emitter.subscribe()
    await emitter.emit(PhaseEvent(phase="x", message="y"))
    assert (await q1.get()).phase == "x"
    assert (await q2.get()).phase == "x"


@pytest.mark.asyncio
async def test_emitter_close_signals_done():
    emitter = EventEmitter()
    q = emitter.subscribe()
    await emitter.emit(DoneEvent(status="completed", severity_counts={"critical": 0, "high": 0, "medium": 0, "low": 0}))
    await emitter.close()
    item = await q.get()
    assert isinstance(item, DoneEvent)
    sentinel = await q.get()
    assert sentinel is None


@pytest.mark.asyncio
async def test_late_subscriber_misses_prior_events_but_gets_new_ones():
    emitter = EventEmitter()
    await emitter.emit(PhaseEvent(phase="early", message="x"))
    q = emitter.subscribe()
    await emitter.emit(PhaseEvent(phase="late", message="y"))
    received = await q.get()
    assert received.phase == "late"

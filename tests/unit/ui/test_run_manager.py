import asyncio
from pathlib import Path
from uuid import UUID

import pytest

from new_app_agent.ui.events import DoneEvent, PhaseEvent
from new_app_agent.ui.run_artifacts import RunArtifacts
from new_app_agent.ui.run_manager import RunBusyError, RunManager


@pytest.mark.asyncio
async def test_start_plan_creates_active_run(tmp_path: Path):
    arts = RunArtifacts(base_dir=tmp_path)
    mgr = RunManager(arts)

    async def runner(*, run_id, emitter, cancel_flag):
        await emitter.emit(PhaseEvent(phase="x", message="y"))
        await emitter.emit(DoneEvent(
            status="completed",
            severity_counts={"critical": 0, "high": 0, "medium": 0, "low": 0},
        ))

    active = await mgr.start_plan(app_id="bap", runner_coro_factory=runner)
    await active.task
    assert mgr.get(active.run_id) is not None


@pytest.mark.asyncio
async def test_busy_run_rejects_second_start(tmp_path: Path):
    arts = RunArtifacts(base_dir=tmp_path)
    mgr = RunManager(arts)
    started = asyncio.Event()
    finish = asyncio.Event()

    async def runner(*, run_id, emitter, cancel_flag):
        started.set()
        await finish.wait()

    await mgr.start_plan(app_id="bap", runner_coro_factory=runner)
    await started.wait()
    with pytest.raises(RunBusyError):
        await mgr.start_plan(app_id="bap", runner_coro_factory=runner)
    finish.set()


@pytest.mark.asyncio
async def test_cancel_sets_flag(tmp_path: Path):
    arts = RunArtifacts(base_dir=tmp_path)
    mgr = RunManager(arts)
    saw_cancel = asyncio.Event()

    async def runner(*, run_id, emitter, cancel_flag):
        await asyncio.wait_for(cancel_flag.wait(), timeout=2.0)
        saw_cancel.set()

    active = await mgr.start_plan(app_id="bap", runner_coro_factory=runner)
    cancelled = await mgr.cancel(active.run_id)
    assert cancelled is True
    await active.task
    assert saw_cancel.is_set()


@pytest.mark.asyncio
async def test_failure_in_runner_writes_partial_run_and_error_event(tmp_path: Path):
    arts = RunArtifacts(base_dir=tmp_path)
    mgr = RunManager(arts)

    async def runner(*, run_id, emitter, cancel_flag):
        raise RuntimeError("boom")

    active = await mgr.start_plan(app_id="bap", runner_coro_factory=runner)
    queue = active.emitter.subscribe()
    await active.task
    items: list = []
    while True:
        try:
            ev = await asyncio.wait_for(queue.get(), timeout=0.3)
        except asyncio.TimeoutError:
            break
        if ev is None:
            break
        items.append(ev)
    types = {type(e).__name__ for e in items}
    assert "ErrorEvent" in types
    assert "DoneEvent" in types
    meta = arts.load_run_meta("bap", active.run_id)
    assert meta["status"] == "failed"

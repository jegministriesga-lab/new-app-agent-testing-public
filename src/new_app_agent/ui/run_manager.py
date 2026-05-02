"""Manages in-flight runs (plan + execute) and their progress streams."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional
from uuid import UUID, uuid4

from ..models import RunResult
from .events import (
    DoneEvent,
    ErrorEvent,
    EventEmitter,
    PhaseEvent,
)
from .run_artifacts import RunArtifacts

log = logging.getLogger(__name__)


@dataclass
class ActiveRun:
    run_id: UUID
    app_id: str
    kind: str  # "plan" | "execute"
    started_at: datetime
    task: asyncio.Task
    emitter: EventEmitter
    cancel_flag: asyncio.Event = field(default_factory=asyncio.Event)


class RunBusyError(RuntimeError):
    """Raised when attempting to start a run while one is already active for the app."""


class RunManager:
    def __init__(self, artifacts: RunArtifacts) -> None:
        self._artifacts = artifacts
        self._active: dict[str, ActiveRun] = {}
        self._all_runs: dict[UUID, ActiveRun] = {}
        self._lock = asyncio.Lock()

    def is_busy(self, app_id: str) -> bool:
        return app_id in self._active

    async def start_plan(
        self, *, app_id: str, runner_coro_factory
    ) -> ActiveRun:
        return await self._start("plan", app_id=app_id, runner_coro_factory=runner_coro_factory)

    async def start_execute(
        self, *, app_id: str, runner_coro_factory
    ) -> ActiveRun:
        return await self._start("execute", app_id=app_id, runner_coro_factory=runner_coro_factory)

    async def _start(
        self, kind: str, *, app_id: str, runner_coro_factory
    ) -> ActiveRun:
        async with self._lock:
            if app_id in self._active:
                raise RunBusyError(f"another run is in progress for {app_id}")
            run_id = uuid4()
            emitter = EventEmitter()
            cancel_flag = asyncio.Event()
            started_at = datetime.now(timezone.utc)

            async def _wrapper() -> None:
                try:
                    await runner_coro_factory(run_id=run_id, emitter=emitter, cancel_flag=cancel_flag)
                except Exception as e:  # noqa: BLE001
                    log.exception("run %s failed", run_id)
                    await emitter.emit(ErrorEvent(message=str(e)))
                    self._artifacts.save_partial_run(
                        app_id, run_id, status="failed",
                        started_at=started_at, finished_at=datetime.now(timezone.utc),
                        error=str(e),
                    )
                    await emitter.emit(DoneEvent(
                        status="failed",
                        severity_counts={"critical": 0, "high": 0, "medium": 0, "low": 0},
                    ))
                finally:
                    await emitter.close()
                    self._active.pop(app_id, None)

            task = asyncio.create_task(_wrapper())
            active = ActiveRun(
                run_id=run_id, app_id=app_id, kind=kind, started_at=started_at,
                task=task, emitter=emitter, cancel_flag=cancel_flag,
            )
            self._active[app_id] = active
            self._all_runs[run_id] = active
            return active

    def get(self, run_id: UUID) -> Optional[ActiveRun]:
        return self._all_runs.get(run_id)

    async def cancel(self, run_id: UUID) -> bool:
        run = self._all_runs.get(run_id)
        if run is None:
            return False
        run.cancel_flag.set()
        return True

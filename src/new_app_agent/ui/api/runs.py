"""Run history, report serving, and SSE streaming."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
import re
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, StreamingResponse

router = APIRouter()
UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


@router.get("/runs")
def list_runs(request: Request, app_id: str | None = None) -> list[dict]:
    state = request.app.state
    if app_id:
        return state.artifacts.list_runs(app_id)
    out: list[dict] = []
    for app in state.registry.list():
        out.extend(state.artifacts.list_runs(app.id))
    out.sort(key=lambda r: r.get("started_at", ""), reverse=True)
    return out


@router.get("/apps/{app_id}/saved-plans")
def list_saved_plans(request: Request, app_id: str) -> list[dict]:
    state = request.app.state
    if state.registry.get(app_id) is None:
        raise HTTPException(status_code=404, detail=f"app {app_id} not found")
    return state.artifacts.list_saved_plans(app_id)


@router.post("/apps/{app_id}/saved-plans/{run_id}/duplicate", status_code=201)
def duplicate_saved_plan(request: Request, app_id: str, run_id: UUID) -> dict:
    """Copy an existing saved plan to a new run_id; return the new run_id."""
    from uuid import uuid4
    state = request.app.state
    if state.registry.get(app_id) is None:
        raise HTTPException(status_code=404, detail=f"app {app_id} not found")
    src_dir = state.artifacts.run_dir(app_id=app_id, run_id=run_id)
    src_plan = src_dir / "plan.yaml"
    if not src_plan.exists():
        raise HTTPException(status_code=404, detail="source plan not found")
    new_id = uuid4()
    yaml_text = src_plan.read_text(encoding="utf-8")
    state.artifacts.save_plan_yaml(app_id, new_id, yaml_text=yaml_text)
    return {"run_id": str(new_id)}


@router.delete("/apps/{app_id}/saved-plans/{run_id}", status_code=204)
def delete_saved_plan(request: Request, app_id: str, run_id: UUID) -> None:
    state = request.app.state
    if state.registry.get(app_id) is None:
        raise HTTPException(status_code=404, detail=f"app {app_id} not found")
    run_dir = state.artifacts.run_dir(app_id=app_id, run_id=run_id)
    if not run_dir.exists() or not (run_dir / "plan.yaml").exists():
        raise HTTPException(status_code=404, detail="saved plan not found")
    if (run_dir / "run.json").exists():
        raise HTTPException(
            status_code=409,
            detail="run was executed; delete from run history instead of saved plans",
        )
    import shutil
    shutil.rmtree(run_dir)


@router.get("/runs/{run_id}")
def get_run(request: Request, run_id: UUID) -> dict:
    state = request.app.state
    for app in state.registry.list():
        run_dir = state.artifacts.run_dir(app_id=app.id, run_id=run_id)
        if (run_dir / "run.json").exists():
            return state.artifacts.load_run_meta(app.id, run_id)
    raise HTTPException(status_code=404, detail="run not found")


@router.get("/runs/{run_id}/report.html")
def report_html(request: Request, run_id: UUID) -> FileResponse:
    return _serve_report_file(request, run_id, "findings.html", "text/html")


@router.get("/runs/{run_id}/report.md")
def report_md(request: Request, run_id: UUID) -> FileResponse:
    return _serve_report_file(request, run_id, "findings.md", "text/markdown")


@router.get("/runs/{run_id}/screenshots/{filename}")
def screenshot(request: Request, run_id: UUID, filename: str) -> FileResponse:
    if "/" in filename or "\\" in filename or filename.startswith("."):
        raise HTTPException(status_code=400, detail="invalid filename")
    state = request.app.state
    for app in state.registry.list():
        run_dir = state.artifacts.run_dir(app_id=app.id, run_id=run_id)
        path = run_dir / "screenshots" / filename
        if path.exists():
            return FileResponse(path)
    raise HTTPException(status_code=404, detail="screenshot not found")


def _serve_report_file(request: Request, run_id: UUID, name: str, media: str) -> FileResponse:
    state = request.app.state
    for app in state.registry.list():
        path = state.artifacts.run_dir(app_id=app.id, run_id=run_id) / name
        if path.exists():
            return FileResponse(path, media_type=media)
    raise HTTPException(status_code=404, detail="report not found")


@router.get("/runs/{run_id}/stream")
async def stream(request: Request, run_id: UUID) -> StreamingResponse:
    """Server-Sent Events stream of progress events for an in-flight run."""
    state = request.app.state
    active = state.run_manager.get(run_id)
    if active is None:
        raise HTTPException(status_code=404, detail="run not found")
    queue = active.emitter.subscribe()

    async def gen():
        while True:
            if await request.is_disconnected():
                break
            try:
                event = await asyncio.wait_for(queue.get(), timeout=15.0)
            except asyncio.TimeoutError:
                # Heartbeat to keep the connection alive across proxies.
                yield b": heartbeat\n\n"
                continue
            if event is None:
                break
            data = event.model_dump_json()
            etype = event.type
            yield f"event: {etype}\ndata: {data}\n\n".encode("utf-8")

    return StreamingResponse(gen(), media_type="text/event-stream")

"""Plan + Execute + Cancel endpoints."""

from pathlib import Path
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request

from ..run_manager import RunBusyError
from ..runners import make_execute_runner, make_plan_runner

router = APIRouter()


@router.post("/apps/{app_id}/plan", status_code=202)
async def start_plan(request: Request, app_id: str, payload: dict | None = None) -> dict:
    payload = payload or {}
    state = request.app.state
    cfg = state.registry.get(app_id)
    if cfg is None:
        raise HTTPException(status_code=404, detail=f"app {app_id} not found")
    api_key = state.secrets.get_anthropic_api_key()
    if not api_key:
        raise HTTPException(status_code=400, detail="Anthropic API key not set")

    from ..config import DEFAULT_PLANNER_MODEL
    runner = make_plan_runner(
        app=cfg,
        anthropic_key=api_key,
        model=payload.get("model", DEFAULT_PLANNER_MODEL),
        focus=payload.get("focus"),
        artifacts=state.artifacts,
    )
    try:
        active = await state.run_manager.start_plan(app_id=app_id, runner_coro_factory=runner)
    except RunBusyError as e:
        raise HTTPException(status_code=409, detail=str(e))
    return {"run_id": str(active.run_id)}


@router.put("/apps/{app_id}/plan/{run_id}", status_code=204)
def save_plan(request: Request, app_id: str, run_id: UUID, payload: dict) -> None:
    """Persist an edited plan back to disk before execute."""
    state = request.app.state
    if state.registry.get(app_id) is None:
        raise HTTPException(status_code=404, detail=f"app {app_id} not found")
    yaml_text = payload.get("yaml")
    if not yaml_text:
        raise HTTPException(status_code=400, detail="yaml field required")
    state.artifacts.save_plan_yaml(app_id, run_id, yaml_text=yaml_text)


@router.post("/apps/{app_id}/execute", status_code=202)
async def start_execute(request: Request, app_id: str, payload: dict) -> dict:
    state = request.app.state
    cfg = state.registry.get(app_id)
    if cfg is None:
        raise HTTPException(status_code=404, detail=f"app {app_id} not found")
    plan_run_id = payload.get("plan_run_id")
    if not plan_run_id:
        raise HTTPException(status_code=400, detail="plan_run_id required")
    plan_path = state.artifacts.run_dir(app_id=app_id, run_id=UUID(plan_run_id)) / "plan.yaml"
    if not plan_path.exists():
        raise HTTPException(status_code=404, detail="plan not found for that run_id")

    api_key = state.secrets.get_anthropic_api_key()
    hmac = state.secrets.get_hmac(app_id)
    if not api_key:
        raise HTTPException(status_code=400, detail="Anthropic API key not set")
    if not hmac:
        raise HTTPException(status_code=400, detail="HMAC secret not set for app")

    secrets_for_personas: dict[str, dict[str, str]] = {}
    provider = cfg.auth_provider.value
    for ps in cfg.personas_seed:
        secrets_for_personas[ps.id] = state.secrets.secrets_for_app(
            app_id, persona_ids=[ps.id], provider=provider,
        )

    from ..config import DEFAULT_EXECUTOR_MODEL, DEFAULT_REPORTER_MODEL
    runner = make_execute_runner(
        app=cfg, plan_path=plan_path, anthropic_key=api_key, hmac_secret=hmac,
        secrets_for_personas=secrets_for_personas,
        executor_model=payload.get("executor_model", DEFAULT_EXECUTOR_MODEL),
        reporter_model=payload.get("reporter_model", DEFAULT_REPORTER_MODEL),
        artifacts=state.artifacts,
    )
    try:
        active = await state.run_manager.start_execute(app_id=app_id, runner_coro_factory=runner)
    except RunBusyError as e:
        raise HTTPException(status_code=409, detail=str(e))
    return {"run_id": str(active.run_id)}


@router.post("/runs/{run_id}/cancel", status_code=204)
async def cancel_run(request: Request, run_id: UUID) -> None:
    ok = await request.app.state.run_manager.cancel(run_id)
    if not ok:
        raise HTTPException(status_code=404, detail="run not found")


import yaml as _yaml
from ...yaml_io import load_plan
from ...models import TestPlan


@router.get("/runs/{run_id}/plan.json")
def get_plan_json(request: Request, run_id: UUID):
    state = request.app.state
    for app in state.registry.list():
        path = state.artifacts.run_dir(app_id=app.id, run_id=run_id) / "plan.yaml"
        if path.exists():
            return load_plan(path).model_dump(mode="json")
    raise HTTPException(status_code=404, detail="plan not found")


@router.put("/apps/{app_id}/plan/{run_id}/structured", status_code=204)
def save_plan_structured(request: Request, app_id: str, run_id: UUID, payload: dict):
    state = request.app.state
    if state.registry.get(app_id) is None:
        raise HTTPException(status_code=404, detail=f"app {app_id} not found")
    plan = TestPlan.model_validate(payload)
    from ...yaml_io import dump_plan
    path = state.artifacts.run_dir(app_id=app_id, run_id=run_id) / "plan.yaml"
    dump_plan(plan, path)

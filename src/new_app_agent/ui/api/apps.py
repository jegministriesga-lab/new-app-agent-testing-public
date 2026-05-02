"""App registry CRUD endpoints."""

from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Request

from ..models import AppConfig
from ..registry import AppRegistryError

router = APIRouter()


@router.get("/apps")
def list_apps(request: Request) -> list[AppConfig]:
    return request.app.state.registry.list()


@router.post("/apps", status_code=201)
def create_app(request: Request, payload: AppConfig) -> AppConfig:
    cfg = payload.model_copy(update={"created_at": datetime.now(timezone.utc)})
    try:
        request.app.state.registry.register(cfg)
    except AppRegistryError as e:
        raise HTTPException(status_code=409, detail=str(e))
    return cfg


@router.get("/apps/{app_id}")
def get_app(request: Request, app_id: str) -> AppConfig:
    cfg = request.app.state.registry.get(app_id)
    if cfg is None:
        raise HTTPException(status_code=404, detail=f"app {app_id} not found")
    return cfg


@router.put("/apps/{app_id}")
def update_app(request: Request, app_id: str, payload: dict) -> AppConfig:
    allowed = {"name", "url", "brief_path", "auth_provider", "auth_config", "personas_seed"}
    fields = {k: v for k, v in payload.items() if k in allowed}
    try:
        return request.app.state.registry.update(app_id, **fields)
    except AppRegistryError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.delete("/apps/{app_id}", status_code=204)
def delete_app(request: Request, app_id: str) -> None:
    cfg = request.app.state.registry.get(app_id)
    if cfg is None:
        raise HTTPException(status_code=404, detail=f"app {app_id} not found")

    persona_ids = [p.id for p in cfg.personas_seed]
    try:
        request.app.state.registry.delete(app_id)
    except AppRegistryError as e:
        raise HTTPException(status_code=404, detail=str(e))
    request.app.state.secrets.clear_app(
        app_id, persona_ids=persona_ids,
        providers=["pco", "supabase"],
    )

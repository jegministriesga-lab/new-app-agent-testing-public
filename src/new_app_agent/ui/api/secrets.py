"""Secrets endpoints — never echo secret values back."""

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict

router = APIRouter()


class HmacBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    value: str


class PersonaCredsBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    persona_id: str
    provider: str  # "pco" | "supabase"
    email: str
    password: str


@router.post("/apps/{app_id}/secrets/hmac", status_code=204)
def set_hmac(request: Request, app_id: str, body: HmacBody) -> None:
    if request.app.state.registry.get(app_id) is None:
        raise HTTPException(status_code=404, detail=f"app {app_id} not found")
    request.app.state.secrets.set_hmac(app_id, body.value)


@router.delete("/apps/{app_id}/secrets/hmac", status_code=204)
def clear_hmac(request: Request, app_id: str) -> None:
    if request.app.state.registry.get(app_id) is None:
        raise HTTPException(status_code=404, detail=f"app {app_id} not found")
    request.app.state.secrets.clear_hmac(app_id)


@router.post("/apps/{app_id}/secrets/persona", status_code=204)
def set_persona_creds(request: Request, app_id: str, body: PersonaCredsBody) -> None:
    if request.app.state.registry.get(app_id) is None:
        raise HTTPException(status_code=404, detail=f"app {app_id} not found")
    if body.provider not in ("pco", "supabase"):
        raise HTTPException(status_code=400, detail=f"unsupported provider {body.provider}")
    request.app.state.secrets.set_persona_creds(
        app_id, body.persona_id, provider=body.provider,
        email=body.email, password=body.password,
    )


@router.get("/apps/{app_id}/secrets/status")
def secrets_status(request: Request, app_id: str) -> dict:
    """Returns a boolean per secret indicating presence (never the value)."""
    if request.app.state.registry.get(app_id) is None:
        raise HTTPException(status_code=404, detail=f"app {app_id} not found")
    s = request.app.state.secrets
    cfg = request.app.state.registry.get(app_id)
    out = {"hmac": s.get_hmac(app_id) is not None, "personas": {}}
    provider = cfg.auth_provider.value
    for ps in cfg.personas_seed:
        out["personas"][ps.id] = {
            "email": s.get_persona_email(app_id, ps.id, provider=provider) is not None,
            "password": s.get_persona_password(app_id, ps.id, provider=provider) is not None,
        }
    return out

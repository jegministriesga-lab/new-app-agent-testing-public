"""Global settings: Anthropic API key + model overrides (via env-only for now)."""

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict

router = APIRouter()


class AnthropicKeyBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    value: str


@router.get("/settings")
def get_settings(request: Request) -> dict:
    s = request.app.state.secrets
    from ..config import DEFAULT_PLANNER_MODEL, DEFAULT_EXECUTOR_MODEL, DEFAULT_REPORTER_MODEL
    # Models are environment-driven for now (Config.from_env). We expose the
    # defaults so the UI can show them; future versions can let users override.
    return {
        "anthropic_api_key_set": s.get_anthropic_api_key() is not None,
        "models": {
            "planner": DEFAULT_PLANNER_MODEL,
            "executor": DEFAULT_EXECUTOR_MODEL,
            "reporter": DEFAULT_REPORTER_MODEL,
        },
    }


@router.put("/settings/anthropic-key", status_code=204)
def set_anthropic_key(request: Request, body: AnthropicKeyBody) -> None:
    if not body.value.strip():
        raise HTTPException(status_code=400, detail="key cannot be empty")
    request.app.state.secrets.set_anthropic_api_key(body.value)


@router.delete("/settings/anthropic-key", status_code=204)
def clear_anthropic_key(request: Request) -> None:
    request.app.state.secrets.clear_anthropic_api_key()

"""FastAPI app factory."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .registry import AppRegistry
from .run_artifacts import RunArtifacts
from .run_manager import RunManager
from .secrets import SecretsStore


def default_base_dir() -> Path:
    return Path.home() / ".new-app-agent"


def create_app(base_dir: Path | None = None) -> FastAPI:
    base = base_dir or default_base_dir()
    app = FastAPI(title="new-app-agent UI")

    app.state.base_dir = base
    app.state.registry = AppRegistry(base_dir=base)
    app.state.secrets = SecretsStore()
    app.state.artifacts = RunArtifacts(base_dir=base)
    app.state.run_manager = RunManager(app.state.artifacts)

    from .api import health, apps, secrets as secrets_router, settings as settings_router, plans, runs
    app.include_router(health.router, prefix="/api")
    app.include_router(apps.router, prefix="/api")
    app.include_router(secrets_router.router, prefix="/api")
    app.include_router(settings_router.router, prefix="/api")
    app.include_router(plans.router, prefix="/api")
    app.include_router(runs.router, prefix="/api")

    static_path = Path(__file__).parent / "static"
    app.mount("/static", StaticFiles(directory=str(static_path)), name="static")

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(static_path / "index.html")

    return app

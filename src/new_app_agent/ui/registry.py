"""Persistence for the app registry: ~/.new-app-agent/apps.json."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

from .models import AppConfig, AppsFile


class AppRegistryError(RuntimeError):
    pass


class AppRegistry:
    def __init__(self, base_dir: Path) -> None:
        self._base = Path(base_dir)
        self._base.mkdir(parents=True, exist_ok=True)
        self._path = self._base / "apps.json"

    def _load(self) -> AppsFile:
        if not self._path.exists():
            return AppsFile(version=1, apps=[])
        return AppsFile.model_validate_json(self._path.read_text(encoding="utf-8"))

    def _save(self, data: AppsFile) -> None:
        self._path.write_text(data.model_dump_json(indent=2), encoding="utf-8")

    def list(self) -> list[AppConfig]:
        return self._load().apps

    def get(self, app_id: str) -> Optional[AppConfig]:
        for app in self.list():
            if app.id == app_id:
                return app
        return None

    def register(self, app: AppConfig) -> None:
        data = self._load()
        if any(a.id == app.id for a in data.apps):
            raise AppRegistryError(f"app id {app.id!r} already exists")
        data.apps.append(app)
        self._save(data)

    def update(self, app_id: str, **fields) -> AppConfig:
        data = self._load()
        for i, app in enumerate(data.apps):
            if app.id == app_id:
                merged = app.model_dump()
                merged.update(fields)
                data.apps[i] = AppConfig.model_validate(merged)
                self._save(data)
                return data.apps[i]
        raise AppRegistryError(f"app id {app_id!r} not found")

    def delete(self, app_id: str) -> None:
        data = self._load()
        before = len(data.apps)
        data.apps = [a for a in data.apps if a.id != app_id]
        if len(data.apps) == before:
            raise AppRegistryError(f"app id {app_id!r} not found")
        self._save(data)

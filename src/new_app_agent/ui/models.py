"""Pydantic models for the UI layer (API + registry)."""

from __future__ import annotations

from datetime import datetime
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field


class AuthProviderType(str, Enum):
    PCO = "pco"
    SUPABASE = "supabase"
    NONE = "none"
    FIXTURE = "fixture"


class PersonaSeed(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    user_id: str


class AppConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    url: str
    brief_path: str
    auth_provider: AuthProviderType
    auth_config: dict[str, str] = Field(default_factory=dict)
    personas_seed: list[PersonaSeed] = Field(default_factory=list)
    created_at: datetime


class AppsFile(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = 1
    apps: list[AppConfig] = Field(default_factory=list)

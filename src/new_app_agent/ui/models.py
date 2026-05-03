"""Pydantic models for the UI layer (API + registry)."""

from __future__ import annotations

from datetime import datetime
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field, field_validator


class AuthProviderType(str, Enum):
    PCO = "pco"
    SUPABASE = "supabase"
    NONE = "none"
    FIXTURE = "fixture"


class PersonaSeed(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    user_id: str

    @field_validator("id")
    @classmethod
    def _id_is_slug(cls, v: str) -> str:
        import re
        if not re.fullmatch(r"[a-z][a-z0-9_-]*", v):
            raise ValueError(
                f"persona id must match [a-z][a-z0-9_-]* (got {v!r}). "
                "Use lowercase letters/digits/underscores/hyphens only — "
                "no spaces, colons, or 'id:' prefixes."
            )
        return v


class AppConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    url: str
    brief_path: str
    auth_provider: AuthProviderType
    auth_config: dict[str, str] = Field(default_factory=dict)
    personas_seed: list[PersonaSeed] = Field(default_factory=list)
    test_mode_path_prefix: str = ""
    created_at: datetime

    @field_validator("url")
    @classmethod
    def _url_has_scheme(cls, v: str) -> str:
        if not (v.startswith("http://") or v.startswith("https://")):
            raise ValueError(
                "url must include http:// or https:// scheme "
                f"(got {v!r}). Example: https://ap.linkedup.com"
            )
        return v.rstrip("/")


class AppsFile(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = 1
    apps: list[AppConfig] = Field(default_factory=list)

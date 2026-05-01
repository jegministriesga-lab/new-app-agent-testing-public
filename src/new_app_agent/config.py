"""Process-wide configuration loaded from environment."""

from __future__ import annotations

import os
from dataclasses import dataclass

DEFAULT_PLANNER_MODEL = "claude-opus-4-7"
DEFAULT_EXECUTOR_MODEL = "claude-sonnet-4-6"
DEFAULT_REPORTER_MODEL = "claude-opus-4-7"


class ConfigError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class Config:
    anthropic_api_key: str
    test_mode_hmac_secret: str
    claude_model: str = DEFAULT_PLANNER_MODEL
    executor_model: str = DEFAULT_EXECUTOR_MODEL
    reporter_model: str = DEFAULT_REPORTER_MODEL

    @classmethod
    def from_env(cls) -> "Config":
        api_key = os.environ.get("ANTHROPIC_API_KEY")
        secret = os.environ.get("TEST_MODE_HMAC_SECRET")
        missing = [name for name, val in
                   (("ANTHROPIC_API_KEY", api_key), ("TEST_MODE_HMAC_SECRET", secret))
                   if not val]
        if missing:
            raise ConfigError(
                f"Missing required environment variables: {', '.join(missing)}"
            )
        return cls(
            anthropic_api_key=api_key,
            test_mode_hmac_secret=secret,
            claude_model=os.environ.get("CLAUDE_MODEL", DEFAULT_PLANNER_MODEL),
            executor_model=os.environ.get("EXECUTOR_MODEL", DEFAULT_EXECUTOR_MODEL),
            reporter_model=os.environ.get("REPORTER_MODEL", DEFAULT_REPORTER_MODEL),
        )
